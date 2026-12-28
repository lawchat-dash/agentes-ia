"""Relatório de atendimento: o que o banco sabe de UMA conta num período. Só leitura, em lotes pequenos.

Os números saem da mesma base do Placar da IA (placar_base): leads, contratos, funil e erros confirmados são os mesmos que
o dono vê lá. Aqui entra o que o Placar não guarda: as conversas, os avisos à equipe, os contratos e os lembretes de cada
lead, para o relatório poder apontar a conversa e a hora que provam cada ponto.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

LOTE_CONVERSAS = 250
CONTEXTO = timedelta(days=5)          # o que veio pouco antes do período: sem isso o começo da conversa fica sem sentido
_NOMES_CRUS = re.compile(r"^[\W\d_]*$")

# Avisos em que a IA chama a equipe e sai da conversa (os mesmos de "Precisa de você", rotas_central_notificacoes).
CHAMADOS = {
    "pediu_humano": "pediu para falar com uma pessoa", "analise_manual": "o caso precisava de análise da equipe",
    "trava_persistente": "a conversa travou e a IA chamou a equipe", "pedido_repetido": "o lead repetiu o mesmo pedido",
    "sinal_analise_humana": "o caso precisava de análise da equipe", "sinal_nao_sabe_ler": "o lead não consegue ler",
    "sinal_ligacao_telefonica": "o lead pediu uma ligação", "sinal_quer_videochamada": "o lead pediu uma videochamada",
    "sinal_atendimento_presencial": "o lead quer ir ao escritório", "sinal_foto_contrato": "o lead mandou foto do contrato",
    "sinal_outro_beneficio": "o lead perguntou de outro benefício", "sinal_contrato_manual": "o contrato precisava ser feito à mão",
    "sinal_dificuldade_assinatura": "o lead teve dificuldade para assinar", "sinal_ofensa_na_assinatura": "o lead se irritou na assinatura",
    "sinal_deficiencia_auditiva": "o lead tem deficiência auditiva",
}
# Conversas que a própria régua do dono tira da conta: não são lead, ou o lead pediu para parar.
FORA_DA_CONTA = {"pediu_para_parar", "engano", "sinal_lead_hostil", "lead_hostil", "contato_interno", "lead_suspeito", "sinal_cliente_antigo",
                 "cliente_antigo"}
_TIPOS_DE_EVENTO = sorted(set(CHAMADOS) | FORA_DA_CONTA | {"contrato_assinado", "contrato_conferido"})


@dataclass
class Mensagem:
    id: str
    autor: str                 # lead, ia, lembrete (follow-up automático), equipe, automatica (aviso do sistema)
    tipo: str                  # texto, audio, video, imagem, documento, figurinha...
    texto: str                 # o que se lê: texto escrito, transcrição ou leitura do arquivo
    em: datetime
    falhou: bool = False


@dataclass
class Conversa:
    id: str
    nome: str
    linha: Any                 # linha do Placar (etapa, contrato, desqualificado, datas)
    etapa: str
    estado: str = ""
    motivo: str = ""
    sessao: str | None = None
    agente: str = ""
    msgs: list[Mensagem] = field(default_factory=list)
    chamados: list[dict[str, Any]] = field(default_factory=list)      # {tipo, em, pausa}
    marcas: set[str] = field(default_factory=set)                     # engano, pediu_para_parar...
    contrato: dict[str, Any] | None = None                            # o último: {gerado_em, assinado_em, situacao}
    lembretes: list[datetime] = field(default_factory=list)

    @property
    def produto(self) -> str:
        return self.linha["produto"]

    @property
    def assinou(self) -> datetime | None:
        return self.linha["assinado_em"]


_DA_LINHA = ("produto", "assinado_em", "em_n2", "desq_em", "criado_em")


def para_json(c: Conversa) -> dict[str, Any]:
    """A conversa num arquivo (só o que a leitura e o fechamento usam)."""
    d = lambda x: x.isoformat() if isinstance(x, datetime) else x                    # noqa: E731
    return {**{k: getattr(c, k) for k in ("id", "nome", "etapa", "estado", "motivo", "sessao", "agente")}, "marcas": sorted(c.marcas),
            "linha": {k: d(c.linha[k]) for k in _DA_LINHA}, "msgs": [[m.id, m.autor, m.tipo, m.texto, d(m.em), m.falhou] for m in c.msgs],
            "chamados": [{**x, "em": d(x["em"])} for x in c.chamados], "lembretes": [d(x) for x in c.lembretes],
            "contrato": {k: d(v) for k, v in c.contrato.items()} if c.contrato else None}


def de_json(x: dict[str, Any]) -> Conversa:
    em = lambda v: datetime.fromisoformat(v) if v else None                          # noqa: E731
    k = x["contrato"]
    return Conversa(id=x["id"], nome=x["nome"], linha={**x["linha"], **{c: em(x["linha"][c]) for c in _DA_LINHA[1:]}}, etapa=x["etapa"],
                    estado=x["estado"], motivo=x["motivo"], sessao=x["sessao"], agente=x["agente"], marcas=set(x["marcas"]),
                    msgs=[Mensagem(i, a, t, txt, em(quando), f) for i, a, t, txt, quando, f in x["msgs"]],
                    chamados=[{**c, "em": em(c["em"])} for c in x["chamados"]], lembretes=[em(v) for v in x["lembretes"]],
                    contrato={**k, "gerado_em": em(k["gerado_em"]), "assinado_em": em(k["assinado_em"])} if k else None)


@dataclass
class DadosDaConta:
    id: str
    nome: str
    config: dict[str, Any]
    base: Any                  # BasePlacar (só esta conta, ou a do painel inteiro)
    conversas: list[Conversa]
    lido_em: datetime


def _j(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except ValueError:
            return {}
    return dict(valor or {})


_FALA_DE_SENHA = re.compile(r"(?i)\b(?:senha|gov(?:\.?br)?|c[oó]digo|acesso|login)\b")
_PARECE_SENHA = re.compile(r"^(?=\S*\d)(?=\S*[^\W\d_]|\S*[@#$%&*!.])\S{5,24}$")
_SENHA_CLARA = re.compile(r"(?i)^(?!\S*r\$|\S+@[\w-]+\.\w)(?=\S*\d)(?=\S*[^\W\d_])(?=\S*[@#$%&!])\S{6,24}$")          # letra, número e símbolo numa palavra só


# "CPF 000 Senha abc123": a senha no meio de um texto. Só vale quando a palavra seguinte tem número ou símbolo.
SENHA_NO_TEXTO = re.compile(r"(?i)\b(senha|password|c[oó]digo(?: de verifica[cç][aã]o)?)((?:\s+(?:d[oae]|n[oa]|meu|minha|seu|sua|gov(?:\.?br)?|inss|site|app|conta|acesso|"
                            r"nova|atual|aqui|é|eh))*\s*[:=-]*\s*)(?=\S*[\d@#$%&*])\S+")


def esconder_senhas(msgs: list[Mensagem]) -> None:
    """O lead manda a senha do gov.br sozinha numa mensagem, perto de alguém falar em senha ou acesso. Ela não sai do banco."""
    for i, m in enumerate(msgs):
        t = m.texto.strip().strip("*_~")
        if m.autor in ("lead", "equipe") and (_SENHA_CLARA.match(t) or (
                _PARECE_SENHA.match(t) and any(_FALA_DE_SENHA.search(x.texto) for x in msgs[max(0, i - 3):i + 3] if x is not m))):
            m.texto = "[senha]"
        elif m.autor in ("lead", "equipe"):
            m.texto = SENHA_NO_TEXTO.sub(lambda x: f"{x.group(1)}{x.group(2)}[oculta]", m.texto)


def nome_do_lead(nome: str | None) -> str:
    """Nome como está no contato, sem enfeite: letra desenhada vira letra comum; emoji, número de telefone ou vazio vira "Lead sem nome"."""
    limpo = " ".join(re.sub(r"[^\w\s.'’-]", " ", unicodedata.normalize("NFKC", nome or "")).split()).strip(" .-_'’")
    if not limpo or _NOMES_CRUS.match(limpo) or len(re.sub(r"\D", "", limpo)) >= 8:
        return "Lead sem nome"
    return _caixa(limpo[:40].rsplit(" ", 1)[0] if len(limpo) > 40 else limpo)


def _caixa(nome: str) -> str:
    if not (nome.isupper() or nome.islower()):
        return nome
    return " ".join(p.lower() if i and p.lower() in ("de", "da", "do", "das", "dos", "e") else ".".join(x.capitalize() for x in p.split("."))
                    for i, p in enumerate(nome.split()))


_ETIQUETA_NO_NOME = re.compile(r"(?i)^(?:(?:ia|cliente|contrato|honor[áa]rios?)\s+)+(?=[^\W\d_]{2})")
_RESTO_DO_NOME = re.compile(r"(?i)\s+-(?:\s.*)?$|[\s.]*\b(?:gmail|hotmail|outlook|yahoo)\b.*$|(?<=[^\W\d_])\s?\d{2,}$")


def nome_para_ver(nome: str) -> str:
    """O nome no relatório: sem o que o escritório anota junto ("cliente FULANO - AUXI") e sem o resto do e-mail ("fulano123 gmail.com")."""
    limpo = nome
    for _ in range(2):
        limpo = _RESTO_DO_NOME.sub("", _ETIQUETA_NO_NOME.sub("", limpo)).strip(" .-")
    limpo = re.sub(r"(?<=[^\W\d_]{3})[._](?=[^\W\d_]{3})", " ", limpo)                    # "jose.silva" do e-mail
    return _caixa(limpo) if limpo else nome


_QUIZ = re.compile(r"^\[Formulário do quiz[^\]]*\]\s*(.*)$", re.S)
_CAMPO_DO_QUIZ = re.compile(r"(?i)^(?:nome informado|\w*clid\b|utm|ip\b)")
_DESTAQUE = re.compile(r"(?<![\w*_~])([*_~]{1,2})(?=\S)([^\n]+?)(?<=\S)\1(?![\w*_~])")


def fala_limpa(texto: str) -> str:
    """A mensagem como aparece no WhatsApp: sem a marcação de negrito e sem o recado que o sistema deixa para a IA junto do formulário."""
    if m := _QUIZ.match(texto):
        respostas = [x for linha in m.group(1).splitlines() if (x := linha.strip(" -\t")) and not _CAMPO_DO_QUIZ.match(x)]
        return "Respondeu ao formulário do anúncio" + (f": {'; '.join(respostas)}" if respostas else "")
    return _DESTAQUE.sub(r"\2", texto.removeprefix("[mensagem aprovada] "))


def so_da_conta(base: Any, id_escritorio: str) -> Any:
    """Cópia da base com uma conta só. As contas do relatório rodam fora do laço do painel; na cópia, a base não muda no meio."""
    from app.gestao.placar_base import BasePlacar
    b = BasePlacar()
    b.leads = {i: r for i, r in list(base.leads.items()) if r["esc"] == id_escritorio}
    b.analise = {i: a for i in b.leads if (a := base.analise.get(i)) is not None}
    for campo in ("travas", "resolvidos", "escritorios", "agentes", "antes_depois", "erros", "auditadas", "cotacao", "atualizado_em"):
        setattr(b, campo, getattr(base, campo))
    b.pronto, b.versao = True, 1
    return b


async def base_da_conta(pool: Any, id_escritorio: str) -> Any:
    """A base do Placar. No painel ela já está em memória; fora dele (script, teste), lê só os leads desta conta."""
    from app.gestao import placar_base
    pronta = placar_base.base()
    if pronta.pronto:
        return so_da_conta(pronta, id_escritorio)
    b = placar_base.BasePlacar()
    agora = await pool.fetchval("select now()")
    await b._ler_fixos(pool)
    ids = [r["id"] for r in await pool.fetch(
        "select id::text as id from agentesia_leads where id_escritorio = $1::uuid order by criado_em", id_escritorio)]
    for i in range(0, len(ids), placar_base.LOTE_LEADS):
        await b._ler_leads(pool, ids[i:i + placar_base.LOTE_LEADS], agora)
    b.atualizado_em, b.pronto, b.versao = agora, True, 1
    return b


_SQL_LEADS = """select l.id::text as id, c.nome, l.estado, l.motivo_estado, l.id_sessao_helena, a.nome as agente
                  from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato
                  left join agentesia_agentes a on a.id = l.id_agente
                 where l.id = any($1::uuid[]) and l.id_escritorio = $2::uuid"""
# A conversa trazida do fluxo antigo (n8n:/weaver:) é de outro robô e fica de fora, como no Placar.
_SQL_MENSAGENS = """select m.id, m.id_lead::text as lead, m.autor, m.tipo, m.texto, m.texto_extraido, m.url_midia, m.enviada_em, m.situacao_envio,
                           m.id_turno is null as sem_turno
                      from agentesia_mensagens m
                     where m.id_lead = any($1::uuid[]) and m.enviada_em >= $2 and coalesce(m.id_externo, '') !~ '^(n8n|weaver):'
                     order by m.id_lead, m.enviada_em, m.id"""
_SQL_EVENTOS = """select e.id_lead::text as lead, e.tipo, e.criado_em, e.detalhe->>'pausa' as pausa from agentesia_eventos e
                   where e.id_lead = any($1::uuid[]) and e.criado_em >= $2 and e.tipo = any($3::text[]) order by e.criado_em"""
_SQL_CONTRATOS = """select k.id_lead::text as lead, k.situacao, k.gerado_em, coalesce(k.lead_assinou_em, k.assinado_em) as assinado_em
                      from agentesia_contratos k where k.id_lead = any($1::uuid[]) order by k.criado_em"""
_SQL_LEMBRETES = """select f.id_lead::text as lead, f.enviado_em from agentesia_followups f
                     where f.id_lead = any($1::uuid[]) and f.situacao = 'enviado' and f.enviado_em >= $2 order by f.enviado_em"""


async def tickets(pool: Any, id_escritorio: str) -> dict[str, float]:
    """{nome do produto: ticket médio}: o que o escritório ajustou ou, sem ajuste, o do catálogo (a mesma regra do Início)."""
    linhas = await pool.fetch(
        """select b.nome, coalesce(nullif(e.config->'ticket_medio_produtos'->>(b.id::text), '')::numeric,
                                   nullif(b.config_modelo->>'ticket_medio', '')::numeric, 0)::float8 as valor
             from agentesia_biblioteca_produtos b join agentesia_escritorios e on e.id = $1::uuid
            where b.id in (select id_produto_biblioteca from agentesia_produtos_ativados where id_escritorio = $1::uuid)""", id_escritorio)
    return {r["nome"]: r["valor"] for r in linhas if r["valor"]}


def _autor(m: Any, boas_vindas: re.Pattern[str]) -> str:
    if m["autor"] == "humano":
        return "automatica" if boas_vindas.match(m["texto"] or "") else "equipe"
    if m["autor"] == "ia":
        return "lembrete" if m["sem_turno"] else "ia"
    return "lead" if m["autor"] == "lead" else "automatica"


def ids_com_movimento(base: Any, id_escritorio: str, de: datetime, ate: datetime) -> list[str]:
    """Leads da conta que chegaram ou conversaram (lead, IA ou equipe) no período, do mais antigo ao mais novo."""
    from app.gestao.placar_calculo import dentro, falou
    saida = []
    for r in base.leads.values():
        if r["esc"] != id_escritorio:
            continue
        a = base.analise.get(r["id"])
        if dentro(r["criado_em"], de, ate) or dentro(r["assinado_em"], de, ate) or (a and (
                falou(a["lead_em"], de, ate) or falou(a["ia_em"], de, ate) or dentro(a["equipe_ult"], de, ate))):
            saida.append((r["criado_em"], r["id"]))
    return [i for _em, i in sorted(saida)]


async def ler(pool: Any, id_escritorio: str, de: datetime, ate: datetime, avisar: Any = None) -> DadosDaConta:
    """Tudo o que o relatório precisa da conta. `avisar(feito, total)` conta o andamento da leitura."""
    from app.gestao.placar_calculo import etapa_agora
    from app.gestao.rotas_equipe_ia import _BOAS_VINDAS
    from app.gestao.rotas_tempo_real import montar_mensagem

    esc = await pool.fetchrow("select id::text as id, nome, config from agentesia_escritorios where id = $1::uuid", id_escritorio)
    if esc is None:
        raise ValueError("Conta não encontrada.")
    base = await base_da_conta(pool, id_escritorio)
    lido_em = await pool.fetchval("select now()")
    boas_vindas, desde = re.compile(_BOAS_VINDAS), de - CONTEXTO
    ids = ids_com_movimento(base, id_escritorio, de, ate)
    conversas: list[Conversa] = []
    for i in range(0, len(ids), LOTE_CONVERSAS):
        lote = ids[i:i + LOTE_CONVERSAS]
        por_id = {}
        for r in await pool.fetch(_SQL_LEADS, lote, id_escritorio):
            linha = base.leads[r["id"]]
            por_id[r["id"]] = Conversa(id=r["id"], nome=nome_do_lead(r["nome"]), linha=linha, etapa=etapa_agora(linha), estado=r["estado"] or "",
                                       motivo=r["motivo_estado"] or "", sessao=r["id_sessao_helena"], agente=r["agente"] or "")
        for m in await pool.fetch(_SQL_MENSAGENS, lote, desde):
            if (c := por_id.get(m["lead"])) is None:
                continue
            vista = montar_mensagem(m)
            texto = "\n".join(x for x in (vista["texto"], vista["entendido"]) if x)
            c.msgs.append(Mensagem(id=vista["id"], autor=_autor(m, boas_vindas), tipo=vista["tipo"], texto=texto.strip(),
                                   em=m["enviada_em"], falhou=vista["falhou"]))
        for e in await pool.fetch(_SQL_EVENTOS, lote, desde, _TIPOS_DE_EVENTO):
            if (c := por_id.get(e["lead"])) is None:
                continue
            if e["tipo"] in CHAMADOS:
                c.chamados.append({"tipo": e["tipo"], "em": e["criado_em"], "pausa": e["pausa"] != "false"})
            elif e["tipo"] in FORA_DA_CONTA:
                c.marcas.add(e["tipo"].removeprefix("sinal_"))
        for k in await pool.fetch(_SQL_CONTRATOS, lote):
            if (c := por_id.get(k["lead"])) is not None and k["gerado_em"]:
                c.contrato = {"gerado_em": k["gerado_em"], "assinado_em": k["assinado_em"], "situacao": k["situacao"]}
        for f in await pool.fetch(_SQL_LEMBRETES, lote, desde):
            if (c := por_id.get(f["lead"])) is not None:
                c.lembretes.append(f["enviado_em"])
        conversas += [por_id[x] for x in lote if x in por_id]
        if avisar:
            await avisar(min(i + LOTE_CONVERSAS, len(ids)), len(ids))
    for c in conversas:
        esconder_senhas(c.msgs)
        # o motivo do estado também diz quem não é lead (gravado sem evento em versões antigas)
        motivo = c.motivo.removeprefix("sinal:")
        if motivo in FORA_DA_CONTA or f"sinal_{motivo}" in FORA_DA_CONTA:
            c.marcas.add(motivo)
    return DadosDaConta(id=esc["id"], nome=esc["nome"], config=_j(esc["config"]) | {"tickets": await tickets(pool, id_escritorio)}, base=base, conversas=conversas, lido_em=lido_em)
