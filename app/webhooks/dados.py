"""O pacote que vai para o sistema do escritório: que dados existem, um exemplo de cada evento e a montagem de verdade.

O mínimo por padrão: nome e telefone do cliente, o caso com o resumo, o departamento, o link da conversa e a situação do
contrato. CPF, RG e endereço (bloco dados_contrato) e a mensagem do cliente só vão se a pessoa ligar na tela.

O resumo do caso é o que o sistema JÁ fez (o do contrato assinado, senão o da qualificação); sem nenhum dos dois, as
respostas que o cliente já deu, em linhas. Nunca há chamada nova de IA aqui.

Duas formas de pacote:
  - padrão: os blocos ligados, sempre com as mesmas chaves (dado que não existe vai como null);
  - campos escolhidos (Requisição HTTP): só o que a pessoa ligou, com o nome que o sistema dela espera ("cliente.nome" no
    destino vira {"cliente": {"nome": ...}}), e valores fixos.
"""

from __future__ import annotations

import copy
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any

from app.webhooks import eventos

VERSAO = 1
MAX_CAMPOS = 60

# O que a pessoa liga e desliga na tela. "campos": (caminho no pacote, nome que ela lê).
# Nesta ordem na tela e no guia: primeiro o que a pessoa reconhece, os códigos por último.
SEMPRE: tuple[tuple[str, str], ...] = (
    ("evento_nome", "Evento"),
    ("ocorrido_em", "Quando aconteceu"),
    ("cliente.nome", "Nome do cliente"),
    ("cliente.telefone_formatado", "Telefone com DDD"),
    ("cliente.telefone", "Telefone (só números, com 55)"),
    ("escritorio.nome", "Escritório"),
    ("teste", "É um teste?"),
    ("id", "Código do evento (não repete)"),
    ("evento", "Evento (código)"),
    ("cliente.id", "Cliente (código, sempre o mesmo)"),
    ("escritorio.id", "Escritório (código)"),
)
BLOCOS: tuple[dict[str, Any], ...] = (
    {"chave": "caso", "nome": "Caso e resumo",
     "descricao": "Benefício, resumo do caso (costuma falar da saúde do cliente) e o motivo do que aconteceu.",
     "padrao": True, "sensivel": False, "selo": "dado de saúde", "campos": (
         ("caso.id", "Atendimento (código)"), ("caso.beneficio", "Benefício"), ("caso.resumo", "Resumo do caso"),
         ("caso.motivo", "Motivo do que aconteceu"))},
    {"chave": "departamento", "nome": "Departamento", "descricao": "Onde a conversa está agora e de onde ela veio.",
     "padrao": True, "sensivel": False, "campos": (
         ("departamento.atual", "Departamento de agora"), ("departamento.codigo", "Departamento de agora (código)"),
         ("departamento.anterior", "Departamento de antes"), ("departamento.anterior_codigo", "Departamento de antes (código)"),
         ("departamento.mudou_por", "Quem mudou (ia, equipe ou sistema)"))},
    {"chave": "atendimento", "nome": "Atendimento", "descricao": "Link da conversa, número do WhatsApp e de onde o cliente veio.",
     "padrao": True, "sensivel": False, "campos": (
         ("atendimento.link_conversa", "Link da conversa"), ("atendimento.numero_whatsapp", "Número que atende"),
         ("atendimento.agente", "Agente de IA"), ("atendimento.origem", "Origem (Instagram, Facebook...)"),
         ("atendimento.anuncio", "Link do anúncio"))},
    {"chave": "contrato", "nome": "Contrato", "descricao": "Situação, datas, assinador e link do contrato.",
     "padrao": True, "sensivel": False, "campos": (
         ("contrato.situacao", "Situação do contrato"), ("contrato.assinador", "Assinador (ZapSign ou TramitaSign)"),
         ("contrato.gerado_em", "Contrato gerado em"), ("contrato.assinado_em", "Contrato assinado em"),
         ("contrato.confirmado_por", "Como sabemos que assinou (assinador, equipe ou card)"), ("contrato.link", "Link do contrato"))},
    {"chave": "dados_contrato", "nome": "Dados pessoais do contrato",
     "descricao": "CPF, RG, estado civil, profissão, endereço, e-mail e o PDF assinado. Ligue para cadastrar o cliente completo.",
     "padrao": False, "sensivel": True, "selo": "documentos e endereço", "campos": (
         ("dados_contrato.nome", "Nome completo"), ("dados_contrato.cpf", "CPF"), ("dados_contrato.rg", "RG"),
         ("dados_contrato.nacionalidade", "Nacionalidade"), ("dados_contrato.naturalidade", "Naturalidade"),
         ("dados_contrato.estado_civil", "Estado civil"), ("dados_contrato.profissao", "Profissão"),
         ("dados_contrato.filiacao", "Filiação"), ("dados_contrato.email", "E-mail"),
         ("dados_contrato.telefone", "Telefone do contrato"),
         ("dados_contrato.endereco.rua", "Rua"), ("dados_contrato.endereco.numero", "Número"),
         ("dados_contrato.endereco.complemento", "Complemento"), ("dados_contrato.endereco.bairro", "Bairro"),
         ("dados_contrato.endereco.cidade", "Cidade"), ("dados_contrato.endereco.estado", "Estado (UF)"),
         ("dados_contrato.endereco.cep", "CEP"),
         ("dados_contrato.menor.nome", "Menor: nome"), ("dados_contrato.menor.cpf", "Menor: CPF"),
         ("dados_contrato.menor.nacionalidade", "Menor: nacionalidade"),
         ("dados_contrato.menor.naturalidade", "Menor: naturalidade"), ("dados_contrato.menor.filiacao", "Menor: filiação"),
         ("dados_contrato.pdf_assinado", "PDF assinado (link)"))},
    {"chave": "mensagem", "nome": "Mensagem do cliente", "descricao": "O que o cliente escreveu ou falou por último.",
     "padrao": False, "sensivel": True, "selo": "conversa", "campos": (
         ("mensagem.texto", "Mensagem do cliente"), ("mensagem.enviada_em", "Mensagem enviada em"))},
)
CHAVES_DE_BLOCO = tuple(b["chave"] for b in BLOCOS)
PADRAO = tuple(b["chave"] for b in BLOCOS if b["padrao"])
CAMINHOS = {caminho: nome for caminho, nome in (*SEMPRE, *(c for b in BLOCOS for c in b["campos"]))}

MUDOU_POR = ("ia", "equipe", "sistema")


# ---------------------------------------------------------------------------- textos
def limpo(texto: Any) -> str | None:
    """Sem emoji nem asterisco do WhatsApp: é texto para gravar em outro sistema. Mantém as linhas. Vazio = None."""
    saida = []
    for c in str(texto or "").replace("\r\n", "\n"):
        if c in "*\ufe0f\u200d\u20e3" or (ord(c) >= 0x2190 and unicodedata.category(c) in ("So", "Sk", "Cs", "Co", "Cn")):
            continue
        saida.append(c if c == "\n" or unicodedata.category(c) != "Cc" else " ")
    linhas = [" ".join(linha.split()) for linha in "".join(saida).split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(linhas)).strip() or None


def _json(valor: Any) -> Any:
    if isinstance(valor, str):
        try:
            return json.loads(valor or "null")
        except ValueError:
            return None
    return valor


def _dict(valor: Any) -> dict[str, Any]:
    lido = _json(valor)
    return lido if isinstance(lido, dict) else {}


def momento(valor: Any) -> str | None:
    """Data e hora de Brasília com o fuso escrito: 2026-12-27T14:32:10-03:00."""
    if not isinstance(valor, datetime):
        return None
    from app.notificacoes import fuso

    valor = valor if valor.tzinfo else valor.replace(tzinfo=timezone.utc)
    return valor.astimezone(fuso()).isoformat(timespec="seconds")


def nome_do_departamento(produto: str | None, config_agente: Any, codigo: str | None) -> str | None:
    if not codigo:
        return None
    from app.acoes import _nome_da_etapa
    from app.automacoes import _nome_legivel

    nome = _nome_da_etapa(produto, config_agente, codigo)
    return _nome_legivel(codigo) if not nome or nome == codigo else str(nome).split("—")[0].strip()


# ---------------------------------------------------------------------------- pacote de verdade
def blocos_que_vao(webhook: dict[str, Any]) -> set[str]:
    """Os blocos que este webhook usa: os ligados ou, com campos escolhidos, os dos campos."""
    campos = _json(webhook.get("campos"))
    if campos is not None:
        return {str(c.get("de") or "").split(".", 1)[0] for c in campos if isinstance(c, dict)} & set(CHAVES_DE_BLOCO)
    return set(webhook.get("blocos") or ()) & set(CHAVES_DE_BLOCO)


_SQL_LEAD = """
select l.id, l.origem, l.id_sessao_helena, ct.id as id_contato, ct.nome, ct.telefone_normalizado,
       ca.numero_normalizado as numero_canal, ag.produto, ag.nome as agente, ag.config as config_agente,
       et.codigo as etapa, es.id as id_escritorio, es.nome as escritorio, es.config as config_escritorio,
       coalesce(ag.modo = 'teste', false) or @@TESTE_LAWCHAT@@ as teste
  from agentesia_leads l
  join agentesia_contatos ct on ct.id = l.id_contato
  join agentesia_escritorios es on es.id = l.id_escritorio
  left join agentesia_canais ca on ca.id = l.id_canal
  left join agentesia_agentes ag on ag.id = l.id_agente
  left join agentesia_agente_etapas et on et.id = l.id_etapa
 where l.id = $1::uuid and l.id_escritorio = $2::uuid"""

# O contrato de que o evento fala (pelo id ou pela versão guardados na hora); sem isso, o assinado, senão o que vale hoje.
_SQL_CONTRATO = """
select id, versao, provedor, link, dados, situacao, gerado_em, assinado_em, lead_assinou_em, arquivo_assinado, resumo
  from agentesia_contratos
 where id_lead = $1::uuid and situacao in ('gerado', 'assinado', 'substituido', 'cancelado')
 order by (id::text = $2::text) desc nulls last, (versao = $3::int) desc nulls last, (situacao = 'assinado') desc,
          (situacao = 'gerado') desc, versao desc limit 1"""

_SQL_RESUMOS = """
select chave_unica, dados from agentesia_acoes
 where id_lead = $1::uuid and chave_unica = any($2::text[])"""

_SQL_MENSAGEM_DO_TURNO = """
select string_agg(coalesce(nullif(btrim(texto), ''), nullif(btrim(texto_extraido), '')), chr(10) order by enviada_em) as texto,
       max(enviada_em) as enviada_em
  from agentesia_mensagens where id_lead = $1::uuid and id_turno = $2::uuid and autor = 'lead'"""

_SQL_ULTIMA_MENSAGEM = """
select coalesce(nullif(btrim(texto), ''), nullif(btrim(texto_extraido), '')) as texto, enviada_em
  from agentesia_mensagens
 where id_lead = $1::uuid and autor = 'lead' and enviada_em <= $2
   and coalesce(nullif(btrim(texto), ''), nullif(btrim(texto_extraido), '')) is not null
 order by enviada_em desc limit 1"""


async def montar(pool: Any, envio: dict[str, Any], quais: set[str]) -> dict[str, Any] | None:
    """O pacote completo dos blocos pedidos, com os dados de verdade. None = o lead já não existe."""
    from app.gestao.leads_de_teste import lead_da_lawchat
    from app.notificacoes import formatar_telefone

    lead = await pool.fetchrow(_SQL_LEAD.replace("@@TESTE_LAWCHAT@@", lead_da_lawchat("l")),
                               str(envio["id_lead"]), str(envio["id_escritorio"]))
    if lead is None:
        return None
    na_hora = _dict(envio.get("dados"))
    evento = envio["evento"]
    contrato = await _contrato(pool, str(envio["id_lead"]), na_hora)
    do_contrato = _dict(contrato["dados"]) if contrato else {}
    pacote: dict[str, Any] = {
        "id": envio["id_evento"], "evento": evento, "evento_nome": eventos.nome(evento),
        "ocorrido_em": momento(envio["ocorrido_em"]), "teste": bool(envio.get("teste") or na_hora.get("teste") or lead["teste"]),
        "versao": VERSAO,
        "escritorio": {"id": str(lead["id_escritorio"]), "nome": lead["escritorio"]},
        # O nome do contrato (completo, digitado para assinar) vale mais que o do perfil do WhatsApp.
        "cliente": {"id": str(lead["id_contato"]), "nome": limpo(do_contrato.get("nome")) or limpo(lead["nome"]),
                    "telefone": lead["telefone_normalizado"],
                    "telefone_formatado": formatar_telefone(lead["telefone_normalizado"]) or None},
    }
    config_agente = _dict(lead["config_agente"])
    if "caso" in quais:
        pacote["caso"] = {"id": str(lead["id"]), "beneficio": await _beneficio(pool, lead["produto"], config_agente),
                          "resumo": await _resumo(pool, str(lead["id"]), contrato), "motivo": na_hora.get("motivo") or None}
    if "departamento" in quais:
        atual, de = na_hora.get("para") or lead["etapa"], na_hora.get("de")
        nome = lambda codigo: nome_do_departamento(lead["produto"], config_agente, codigo)      # noqa: E731
        pacote["departamento"] = {
            "atual": nome(atual), "codigo": atual or None, "anterior": nome(de), "anterior_codigo": de or None,
            "mudou_por": na_hora.get("por") if de and na_hora.get("por") in MUDOU_POR else None}
    if "atendimento" in quais:
        from app.cerebro.sinais import link_da_conversa
        from app.notificacoes import origem_do_lead

        fonte, anuncio = origem_do_lead(_json(lead["origem"]))
        pacote["atendimento"] = {
            "link_conversa": link_da_conversa(_dict(lead["config_escritorio"]), lead["id_sessao_helena"]),
            "numero_whatsapp": lead["numero_canal"], "agente": lead["agente"], "origem": fonte, "anuncio": anuncio}
    if "contrato" in quais:
        pacote["contrato"] = _bloco_contrato(contrato, evento, envio["ocorrido_em"], na_hora)
    if "dados_contrato" in quais:
        pacote["dados_contrato"] = _bloco_dados(do_contrato, contrato)
    if "mensagem" in quais:
        pacote["mensagem"] = await _mensagem(pool, str(lead["id"]), na_hora.get("turno"), envio["ocorrido_em"])
    if pacote["teste"]:
        marcar_teste(pacote)
    return pacote


def marcar_teste(pacote: dict[str, Any]) -> None:
    """Quem escolhe os campos pode não mandar o campo "teste": o nome também diz, para ninguém virar cliente por engano."""
    for bloco in (pacote["cliente"], pacote.get("dados_contrato") or {}):
        if "nome" in bloco:
            bloco["nome"] = f"{bloco['nome'] or 'Cliente'} (teste)"


async def _contrato(pool: Any, id_lead: str, na_hora: dict[str, Any]) -> dict[str, Any] | None:
    versao = na_hora.get("versao_contrato")
    linha = await pool.fetchrow(_SQL_CONTRATO, id_lead, na_hora.get("id_contrato"), int(versao) if versao else None)
    return dict(linha) if linha else None


# O evento diz a situação: se o envio atrasou e o contrato já andou, o pacote continua contando o que aconteceu.
_SITUACAO_DO_EVENTO = {"aguardando_assinatura": "aguardando_assinatura", eventos.ASSINADO: "assinado",
                       "contrato_recusado": "cancelado"}
_SITUACAO = {"gerado": "aguardando_assinatura", "assinado": "assinado", "cancelado": "cancelado", "substituido": "substituido"}


def _bloco_contrato(contrato: dict[str, Any] | None, evento: str, ocorrido_em: datetime, na_hora: dict[str, Any]) -> dict[str, Any] | None:
    from app.contrato import assinador

    situacao = _SITUACAO_DO_EVENTO.get(evento) or (_SITUACAO.get(contrato["situacao"]) if contrato else None)
    if not situacao:
        return None
    do_sistema = bool(contrato) and (situacao != "assinado" or contrato["situacao"] == "assinado")
    assinado_em = (contrato.get("lead_assinou_em") or contrato.get("assinado_em")) if contrato and contrato["situacao"] == "assinado" else None
    return {
        "situacao": situacao,
        # Fechado fora do assinador do sistema (a equipe conferiu ou moveu o card): sem assinador e com a data de quando
        # o contrato passou a contar.
        "assinador": assinador.nome(contrato["provedor"]) if do_sistema else None,
        "gerado_em": momento(contrato["gerado_em"]) if contrato else None,
        "assinado_em": (momento(assinado_em) if assinado_em else na_hora.get("assinado_em") or momento(ocorrido_em)) if situacao == "assinado" else None,
        "confirmado_por": None if situacao != "assinado" else "assinador" if do_sistema else na_hora.get("confirmado_por") or "equipe",
        "link": contrato["link"] if do_sistema else None}


def _bloco_dados(dados: dict[str, Any], contrato: dict[str, Any] | None) -> dict[str, Any] | None:
    if not dados:
        return None
    v = lambda campo: str(dados.get(campo) or "").strip() or None                               # noqa: E731
    menor = {"nome": v("nomecompletomenor"), "cpf": v("cpfdomenor"), "nacionalidade": v("nacionalidadedomenor"),
             "naturalidade": v("naturalidadedomenor"), "filiacao": v("filiacaodomenor")}
    from app.acoes import _pdf_guardado

    pdf = (contrato or {}).get("arquivo_assinado")
    return {
        "nome": v("nome"), "cpf": v("cpf"), "rg": v("rg"), "nacionalidade": v("nacionalidade"), "naturalidade": v("naturalidade"),
        "estado_civil": v("estado_civil"), "profissao": v("profissao"), "filiacao": v("filiacao"), "email": v("email"),
        "telefone": v("telefone"),
        "endereco": {"rua": v("endereco"), "numero": v("numero"), "complemento": v("complemento"), "bairro": v("bairro"),
                     "cidade": v("cidade"), "estado": v("estado"), "cep": v("cep")},
        "menor": menor if any(menor.values()) else None,
        "pdf_assinado": pdf if _pdf_guardado(pdf) else None}


async def _beneficio(pool: Any, produto: str | None, config_agente: dict[str, Any]) -> str | None:
    from app.contrato import resumo as cresumo

    nome = cresumo.nome_do_caso(produto, config_agente, await cresumo.nome_da_biblioteca(pool, config_agente))
    return None if nome == "não informado" else nome


async def _resumo(pool: Any, id_lead: str, contrato: dict[str, Any] | None) -> str | None:
    if contrato and contrato["situacao"] == "assinado" and (pronto := limpo(contrato.get("resumo"))):
        return pronto
    chaves = {"fechado": f"{id_lead}:fechado:aviso", "card": f"{id_lead}:resumir_qualificacao:card",
              "nota": f"{id_lead}:resumir_qualificacao:nota"}
    achados = {r["chave_unica"]: _dict(r["dados"]) for r in await pool.fetch(_SQL_RESUMOS, id_lead, list(chaves.values()))}
    for origem in ("fechado", "card", "nota"):
        dados = achados.get(chaves[origem]) or {}
        texto = dados.get("resumo") or (_sem_cabecalho(dados.get("texto")) if origem == "nota" else None)
        if pronto := limpo(texto):
            return pronto
    return await _respostas(pool, id_lead)


def _sem_cabecalho(nota: Any) -> str:
    """A nota do atendimento começa com o título e o "Caso": o benefício já vai no campo dele."""
    return "\n".join(l for l in str(nota or "").splitlines() if not l.strip().startswith(("📝", "📂 Caso:")))


async def _respostas(pool: Any, id_lead: str) -> str | None:
    """Sem resumo ainda (conversa no começo): o que o cliente já respondeu, uma linha por resposta. As mesmas regras da
    ficha da equipe: documento, contato, endereço e texto livre de saúde ficam de fora."""
    from app.cerebro import ficha

    linhas = await pool.fetch(
        "select chave, valor from agentesia_lead_fatos where id_lead = $1::uuid and substituido_em is null order by criado_em, chave",
        id_lead)
    textos = []
    for linha in linhas:
        chave, valor = linha["chave"], _json(linha["valor"])
        if chave not in ficha.ROTULOS_FATO or chave in ficha.FORA_DA_FICHA or chave in ("nome", "nome_completo", "cpf"):
            continue
        if valor in (None, "") or isinstance(valor, (dict, list)):
            continue
        textos.append(f"{ficha.ROTULOS_FATO[chave]}: {ficha._valor(chave, valor)}")
    return limpo("\n".join(textos))


async def _mensagem(pool: Any, id_lead: str, id_turno: str | None, ocorrido_em: datetime) -> dict[str, Any] | None:
    linha = await pool.fetchrow(_SQL_MENSAGEM_DO_TURNO, id_lead, id_turno) if id_turno else None
    if not linha or not linha["texto"]:
        linha = await pool.fetchrow(_SQL_ULTIMA_MENSAGEM, id_lead, ocorrido_em)
    return {"texto": linha["texto"][:4000], "enviada_em": momento(linha["enviada_em"])} if linha and linha["texto"] else None


# ---------------------------------------------------------------------------- forma final
def moldar(pacote: dict[str, Any], webhook: dict[str, Any]) -> dict[str, Any]:
    """O corpo como este webhook pediu: o pacote com os blocos ligados ou só os campos escolhidos."""
    campos = _json(webhook.get("campos"))
    if campos is None:
        ligados = set(webhook.get("blocos") or ())
        return {k: v for k, v in pacote.items() if k not in CHAVES_DE_BLOCO or k in ligados}
    corpo: dict[str, Any] = {}
    for campo in campos:
        _por(corpo, campo["para"], campo["valor"] if "valor" in campo else _pegar(pacote, campo["de"]))
    return corpo


def _pegar(pacote: dict[str, Any], caminho: str) -> Any:
    valor: Any = pacote
    for parte in caminho.split("."):
        valor = valor.get(parte) if isinstance(valor, dict) else None
    return valor


def _por(corpo: dict[str, Any], caminho: str, valor: Any) -> None:
    *pais, ultimo = caminho.split(".")
    for parte in pais:
        corpo = corpo.setdefault(parte, {})
    corpo[ultimo] = valor


def conferir_campos(campos: list[dict[str, Any]]) -> str | None:
    """None = pode gravar; senão, o que a pessoa precisa corrigir."""
    if not campos:
        return "Escolha pelo menos um campo para enviar."
    if len(campos) > MAX_CAMPOS:
        return f"São no máximo {MAX_CAMPOS} campos."
    vistos: set[str] = set()
    for campo in campos:
        para = campo.get("para") or ""
        if not re.fullmatch(r"[^\s.\x00-\x1f\"\\][^.\x00-\x1f\"\\]{0,79}(?:\.[^\s.\x00-\x1f\"\\][^.\x00-\x1f\"\\]{0,79}){0,5}", para):
            return f"O nome “{para}” não é válido: use o nome que o seu sistema espera, com ponto só para separar níveis."
        if "valor" not in campo and campo.get("de") not in CAMINHOS:
            return f"Escolha o que vai no campo “{para}”."
        if para in vistos:
            return f"O nome “{para}” está repetido."
        vistos.add(para)
    for para in vistos:
        partes = para.split(".")
        if any(".".join(partes[:n]) in vistos for n in range(1, len(partes))):
            return f"O campo “{para}” não pode ficar dentro de outro que já tem um valor."
    return None


def escrever(corpo: dict[str, Any]) -> str:
    return json.dumps(corpo, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------- exemplos (tela, botão Testar e guia)
_RESUMO_EXEMPLO = (
    "Resumo do caso:\nMaria trabalhava de carteira assinada em 2021 quando sofreu um acidente de moto e quebrou o "
    "tornozelo direito. Ficou afastada pelo INSS por 4 meses e voltou ao trabalho com dor e limitação para andar.\n\n"
    "Pontos de atenção:\nTem os laudos da época. Nunca teve advogado neste caso.")
_EXEMPLO: dict[str, Any] = {
    "cliente": {"id": "7b1f6a52-3c0d-4a7e-9d55-1f0c8e2b9a01", "nome": "Maria Souza", "telefone": "5511900000000",
                "telefone_formatado": "(11) 90000-0000"},
    "caso": {"id": "c2d9e4b8-61f7-4e0b-8a2c-5b7d3f9e1c02", "beneficio": "Auxílio-Acidente", "resumo": _RESUMO_EXEMPLO,
             "motivo": None},
    "atendimento": {"link_conversa": "https://atendimento.exemplo.com.br/conversa/123", "numero_whatsapp": "5511900000001",
                    "agente": "Auxílio-Acidente", "origem": "INSTAGRAM", "anuncio": "https://www.instagram.com/p/exemplo"},
    "dados_contrato": {
        "nome": "Maria Souza", "cpf": "529.982.247-25", "rg": "12.345.678-9", "nacionalidade": "brasileira",
        "naturalidade": "São Paulo", "estado_civil": "casada", "profissao": "auxiliar de produção", "filiacao": None,
        "email": "maria@example.com", "telefone": "(11) 90000-0000",
        "endereco": {"rua": "Rua das Flores", "numero": "100", "complemento": "Apto 12", "bairro": "Centro",
                     "cidade": "São Paulo", "estado": "SP", "cep": "01001-000"},
        "menor": None, "pdf_assinado": None},
}
# (departamento de agora, de antes) em cada evento; os que não estão aqui acontecem no SDR, sem troca.
_ONDE = {"lead_qualificado": ("closer", "sdr"), eventos.MUDOU: ("closer", "sdr"), "aceitou_honorarios": ("closer", None),
         "coleta_dados": ("contratos", "closer"), "aguardando_assinatura": ("assinatura", "contratos"),
         eventos.ASSINADO: ("contrato_assinado", "assinatura"), "desqualificado": ("desqualificado", "sdr"),
         "ofensa_na_assinatura": ("assinatura", None), "foto_contrato": ("contratos", None),
         "endereco_sem_falar": ("contratos", None), "contrato_manual": ("contratos", None),
         "dificuldade_assinatura": ("assinatura", None), "contrato_falhou": ("contratos", None),
         "contrato_recusado": ("assinatura", None), "muitas_objecoes": ("closer", None)}
_MOTIVO = {"desqualificado": "Já tem advogado cuidando deste caso", "contrato_falhou": "O modelo do contrato foi excluído no assinador",
           "contrato_recusado": "O contrato foi cancelado ou recusado", eventos.PAUSADA: "O cliente pediu para falar com uma pessoa",
           "fora_do_chat": "O cliente pede uma ligação", "trava": "A conversa travou e precisa da equipe"}
_MENSAGEM = {"lead_novo": "Oi, vi o anúncio do auxílio-acidente", "aceitou_honorarios": "Pode ser, aceito sim",
             "pediu_humano": "Quero falar com uma pessoa", "fora_do_chat": "Pode me ligar?", "desqualificado": "Já tenho advogado sim"}
_CONTRATO = {"aguardando_assinatura": "aguardando_assinatura", eventos.ASSINADO: "assinado", "contrato_recusado": "cancelado",
             "dificuldade_assinatura": "aguardando_assinatura", "ofensa_na_assinatura": "aguardando_assinatura"}


def exemplo(evento: str, *, escritorio: dict[str, Any] | None = None, teste: bool = True, id_evento: str | None = None,
            quando: datetime | None = None) -> dict[str, Any]:
    """Pacote completo (todos os blocos) com dados de mentira, coerente com o evento."""
    from app.automacoes import _nome_legivel

    quando = quando or datetime.now(timezone.utc)
    agora, antes = _ONDE.get(evento, ("sdr", None))
    base = copy.deepcopy(_EXEMPLO)
    if teste:
        marcar_teste(base)
    base["caso"]["motivo"] = _MOTIVO.get(evento)
    if evento == "lead_novo":
        base["caso"]["resumo"] = None
    situacao = _CONTRATO.get(evento)
    contrato = None if not situacao else {
        "situacao": situacao, "assinador": "ZapSign", "gerado_em": momento(quando - timedelta(hours=2)),
        "assinado_em": momento(quando) if situacao == "assinado" else None,
        "confirmado_por": "assinador" if situacao == "assinado" else None,
        "link": "https://app.zapsign.com.br/verificar/exemplo"}
    if situacao == "assinado":
        base["dados_contrato"]["pdf_assinado"] = "https://arquivos.exemplo.com.br/contratos/exemplo.pdf"
    return {
        "id": id_evento or "evt_0f4d2c9b7a6e4b1d8c3f5a2e9d7b6c10", "evento": evento, "evento_nome": eventos.nome(evento),
        "ocorrido_em": momento(quando), "teste": teste, "versao": VERSAO,
        "escritorio": escritorio or {"id": "e5a1c7d3-2b48-4f96-8c0a-7d6e9b3f4a03", "nome": "Seu escritório"},
        "cliente": base["cliente"], "caso": base["caso"],
        "departamento": {"atual": _nome_legivel(agora), "codigo": agora, "anterior": _nome_legivel(antes) if antes else None,
                         "anterior_codigo": antes, "mudou_por": ("sistema" if situacao else "ia") if antes else None},
        "atendimento": base["atendimento"], "contrato": contrato,
        "dados_contrato": base["dados_contrato"] if agora in ("assinatura", "contrato_assinado") else None,
        "mensagem": {"texto": _MENSAGEM.get(evento, "Certo, obrigada"), "enviada_em": momento(quando - timedelta(minutes=1))}}
