"""Integração com a Inlead (quizzes e formulários de captação, inlead.digital). Pedido do dono, 15/12.

Como funciona:
  1. Em Integrações › Inlead o escritório cria um LINK (webhook) e liga o link a um agente ativo. Cada link tem a
     própria URL, com segredo derivado do id do link (vazar um link não abre os outros nem o resto da conta):
         {AGENTESIA_URL_PUBLICA}/webhook/inlead/{id_link}?segredo=HMAC(AGENTESIA_WEBHOOK_SEGREDO, "inlead:{id_link}")
  2. O escritório cola a URL na Inlead (funil › Configurações › Webhooks › API URL). A Inlead manda um POST a cada
     etapa do quiz; só a ETAPA FINAL vale (o campo `lead_completo`, que o funil grava no último botão: dá para trocar
     o nome do campo no link). O `code` da Inlead é único por lead: o mesmo lead nunca começa duas conversas.
  3. As respostas viram a 1ª "fala" do lead na memória da IA (como o n8n fazia com o INSERE PERGUNTA/RESPOSTA), com
     uma marca dizendo que veio do formulário e que é a IA quem começa. O turno roda pelo caminho normal do lead
     (app/pipeline.py: card e etiqueta SDR, abertura do roteiro com vídeo e apresentação, follow-ups). Como o lead
     ainda não tem atendimento na Central, a 1ª parte da resposta abre o atendimento (chat/v1/message/send com
     forceStartSession) e as outras seguem no atendimento aberto.
  4. Assim que o atendimento abre, sai uma nota interna com tudo o que o lead preencheu.

Quem já é lead no número (já conversou) não ganha conversa nova: o recebido fica registrado como "já era lead" e, se
houver atendimento aberto, ganha a nota com as respostas (mesma regra do "Já é lead" do n8n).

Tabelas: agentesia_inlead_links e agentesia_inlead_recebidos (db/migracoes/026_agentesia_inlead.sql).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

log = logging.getLogger(__name__)

# Tarefas soltas (etiqueta, nota): o asyncio só guarda referência fraca, e sem esta o coletor podia apagá-las no meio.
_SOLTAS: set[asyncio.Future[Any]] = set()


def _soltar(passo: Any) -> None:
    tarefa = asyncio.ensure_future(passo)
    _SOLTAS.add(tarefa)
    tarefa.add_done_callback(_SOLTAS.discard)

CAMPO_FINAL_PADRAO = "lead_completo"
ETIQUETA_FORMULARIO = "📝Formulário"
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")

# Marca que abre a 1ª fala do lead. Fica no histórico (a IA lê) e diz o que fazer; as linhas de baixo são as respostas.
MARCA_FORMULARIO = ("[Formulário do quiz preenchido pelo lead (Inlead). Ele ainda NÃO escreveu no WhatsApp: é você quem "
                    "começa a conversa agora. Faça a abertura normal do roteiro (apresentação e, se o roteiro tiver, o "
                    "vídeo inicial), diga em poucas palavras que recebeu as respostas do formulário e siga com a próxima "
                    "pergunta que falta. As respostas abaixo são do próprio lead, marcadas por ele no quiz: valem como "
                    "já respondidas. Não pergunte de novo o que já está respondido abaixo; o que estiver vago, "
                    "confirme numa pergunta curta.]")

# Número oficial (API da Meta, 17/12): a conversa começou pela mensagem aprovada e o formulário só entra na memória
# quando o lead responde (logo antes da resposta dele). Aí é a vez da IA, com a resposta do lead na mão.
MARCA_FORMULARIO_MODELO = ("[Formulário do quiz preenchido pelo lead (Inlead). A conversa começou pela mensagem aprovada que "
                           "o escritório mandou (logo abaixo) e o lead acabou de responder. Faça a abertura normal do "
                           "roteiro (apresentação e, se o roteiro tiver, o vídeo inicial), responda ao que o lead disse, "
                           "diga em poucas palavras que recebeu as respostas do formulário e siga com a próxima pergunta "
                           "que falta. As respostas abaixo são do próprio lead, marcadas por ele no quiz: valem como já "
                           "respondidas. Não pergunte de novo o que já está respondido abaixo; o que estiver vago, "
                           "confirme numa pergunta curta.]")

# Campos que nunca viram pergunta (comparação por PARTE da chave: "ip" não barra "tipo_acidente").
_IGNORAR = {
    "code", "nome", "name", "nome_completo", "telefone", "phone", "whatsapp", "celular", "tel", "email", "e-mail",
    "e_mail", "mail", "created", "updated", "token", "funnel", "funil", "ip", "user_agent", "referer", "timestamp",
    "score", "responses", "tracking", "cidade", "estado", "uf", "city", "state", "municipio", "utm",
    # Código do anúncio na URL do quiz (21/12: "Fbclid? IwZXh0..." ia para a memória da IA como resposta do lead).
    "fbclid", "gclid", "gbraid", "wbraid", "ttclid", "msclkid", "fbc", "fbp", "_fbc", "_fbp", "xcod", "sck", "src",
}
# Eventos de botão/tela que a Inlead manda com id de componente ("4l5CJz": "clicked"): não são resposta.
_EVENTOS = {"clicked", "loaded", "viewed", "visible", "seen", "submitted"}
_SIM = {"clicked", "yes", "sim", "true", "s", "y"}
_NAO = {"no", "nao", "não", "false", "n"}


# ----------------------------------------------------------------------------- segredo e URL
def segredo_do_link(id_link: str) -> str | None:
    from app.canal.webhook import _derivar
    if not _UUID.fullmatch(id_link or ""):
        return None
    return _derivar(f"inlead:{id_link.lower()}")


def url_do_link(id_link: str) -> str | None:
    base = os.environ.get("AGENTESIA_URL_PUBLICA", "").rstrip("/")
    segredo = segredo_do_link(id_link)
    if not base or not segredo:
        return None
    return f"{base}/webhook/inlead/{id_link.lower()}?segredo={segredo}"


# ----------------------------------------------------------------------------- leitura do formulário
@dataclass
class Formulario:
    code: str | None
    nome: str | None
    telefone: str | None                 # normalizado (55 + DDD + número, com o nono dígito)
    telefone_bruto: str | None
    email: str | None = None
    cidade: str | None = None
    estado: str | None = None
    pontuacao: Any = None
    respostas: list[dict[str, str]] = field(default_factory=list)   # [{"campo", "pergunta", "resposta"}]

    @property
    def primeiro_nome(self) -> str | None:
        if not self.nome:
            return None
        p = self.nome.strip().split()[0]
        return p[:1].upper() + p[1:].lower() if p else None

    @property
    def localizacao(self) -> str | None:
        return " / ".join(x for x in (self.cidade, self.estado) if x) or None


def achatar(obj: Any, prefixo: str = "", saida: dict[str, Any] | None = None) -> dict[str, Any]:
    """{"a": {"b": 1}} -> {"a.b": 1}; listas viram texto separado por vírgula (igual ao código do n8n)."""
    saida = {} if saida is None else saida
    for k, v in (obj or {}).items() if isinstance(obj, dict) else []:
        chave = f"{prefixo}.{k}" if prefixo else str(k)
        if isinstance(v, dict):
            achatar(v, chave, saida)
        else:
            saida[chave] = ", ".join(str(x) for x in v) if isinstance(v, list) else v
    return saida


def _id_de_componente(campo: str) -> bool:
    """Id que a Inlead gera para o componente (gHs8lj, TKyEXY, 4l5CJz): 5 a 8 letras/números, sem _, com maiúscula e
    minúscula (ou dígito e letra) misturadas."""
    if not re.fullmatch(r"[A-Za-z0-9]{5,8}", campo or ""):
        return False
    mai, mini, dig = (bool(re.search(p, campo)) for p in (r"[A-Z]", r"[a-z]", r"\d"))
    return (mai and mini) or (dig and (mai or mini))


def _sem_sufixo(campo: str) -> str:
    """"opcoes_e85T0g" -> "opcoes" (a Inlead põe o id do componente no fim do nome padrão)."""
    partes = campo.split("_")
    if len(partes) > 1 and _id_de_componente(partes[-1]):
        return "_".join(partes[:-1])
    return campo


# O nome do campo vem sem acento ("ficou_com_limitacao"): as palavras comuns do quiz voltam com acento, para a IA e a
# nota lerem português de verdade. Só palavra inteira; o resto fica como veio.
_ACENTOS = {"nao": "não", "ja": "já", "voce": "você", "auxilio": "auxílio", "beneficio": "benefício", "inss": "INSS",
            "clt": "CLT", "previdencia": "previdência", "salario": "salário", "ultimo": "último", "ultima": "última",
            "ha": "há", "mes": "mês", "medico": "médico", "pericia": "perícia", "acidentario": "acidentário",
            "doenca": "doença", "sequelas": "sequelas", "carteira": "carteira", "orgao": "órgão", "familia": "família",
            "crianca": "criança", "idoso": "idoso", "deficiencia": "deficiência", "renda": "renda", "periodo": "período"}
_GENERICOS = {"opcoes", "opcao", "texto", "campo", "input", "botao", "pergunta", "resposta", "escolha", "selecao"}


def _com_acento(texto: str) -> str:
    def trocar(m: re.Match[str]) -> str:
        p = m.group(0)
        b = p.lower()
        novo = _ACENTOS.get(b)
        if novo is None and len(b) > 4:
            for fim, troca in (("coes", "ções"), ("cao", "ção"), ("soes", "sões"), ("sao", "são")):
                if b.endswith(fim):
                    novo = b[: -len(fim)] + troca
                    break
        if novo is None:
            return p
        return novo if not p[:1].isupper() or novo.isupper() else novo[:1].upper() + novo[1:]
    return re.sub(r"[A-Za-z]+", trocar, texto)


def _generico(campo: str) -> bool:
    """Nome padrão que a Inlead dá ao componente ("opcoes_e85T0g"): não diz qual foi a pergunta."""
    return _sem_sufixo(campo).lower() in _GENERICOS and _sem_sufixo(campo) != campo


def _rotulo(campo: str) -> str:
    texto = _sem_sufixo(campo).replace("_", " ").replace("-", " ").replace("?", "").strip()
    texto = _com_acento(re.sub(r"\s+", " ", texto))
    return (texto[:1].upper() + texto[1:] + "?") if texto else "Resposta?"


def _valor(v: Any) -> str:
    if v is True:
        return "Sim"
    if v is False:
        return "Não"
    s = str(v).strip()
    if s.lower() in _SIM:
        return "Sim"
    if s.lower() in _NAO:
        return "Não"
    # "menos_6m", "acima_7000", "acidente_esportivo": código da opção -> texto legível
    if re.fullmatch(r"[a-z0-9_]+", s) and "_" in s:
        s = _com_acento(s.replace("_", " "))
    return s


def _pegar(plano: dict[str, Any], *nomes: str) -> Any:
    for nome in nomes:
        alvo = nome.lower()
        for k, v in plano.items():
            kk = k.lower()
            if (kk == alvo or kk.endswith("." + alvo)) and v not in ("", None):
                return v
    return None


def ler_formulario(corpo: dict[str, Any], perguntas: dict[str, str] | None = None) -> Formulario:
    """O POST da Inlead (o body do webhook) -> nome, telefone e a lista de perguntas e respostas.

    perguntas: o texto de cada campo (configurável no link: "afastamento_inss" -> "Ficou afastado pelo INSS?"). Campo
    com texto configurado entra sempre, mesmo com cara de id de componente."""
    from app.canal.helena import normalizar_telefone

    perguntas = {str(k).strip(): str(v).strip() for k, v in (perguntas or {}).items() if str(k).strip() and str(v).strip()}
    plano = achatar(corpo if isinstance(corpo, dict) else {})
    telefone_bruto = _pegar(plano, "celular", "telefone", "phone", "whatsapp", "tel")
    nome = _pegar(plano, "nome", "name", "nome_completo")
    f = Formulario(
        code=str(_pegar(plano, "code") or "").strip() or None,
        nome=str(nome).strip()[:120] if nome else None,
        telefone=normalizar_telefone(telefone_bruto) if telefone_bruto else None,
        telefone_bruto=str(telefone_bruto) if telefone_bruto else None,
        email=str(_pegar(plano, "email", "e_mail", "mail") or "").strip() or None,
        cidade=str(_pegar(plano, "cidade", "city", "municipio") or "").strip() or None,
        estado=str(_pegar(plano, "estado", "uf", "state") or "").strip() or None,
        pontuacao=plano.get("score"),
    )
    vistos: set[str] = set()
    for chave, valor in plano.items():
        if valor in ("", None) or isinstance(valor, (dict, list)):
            continue
        campo = chave.split(".")[-1]
        partes = [p.lower() for p in chave.split(".")]
        texto_configurado = perguntas.get(campo) or perguntas.get(chave)
        if not texto_configurado:
            if any(p in _IGNORAR or p.startswith("utm_") for p in partes) or campo.lower() == CAMPO_FINAL_PADRAO:
                continue
            if str(valor).strip().lower() in _EVENTOS:       # botão de avançar ("clique_calculo": "clicked")
                continue
            if _id_de_componente(campo):
                # Botão/tela ("clicked", "loaded") não é resposta; texto livre digitado num campo sem nome é.
                if str(valor).strip().lower() in _EVENTOS or len(str(valor).strip()) < 2:
                    continue
                texto_configurado = "Resposta escrita pelo lead?"
        if campo in vistos:
            continue
        vistos.add(campo)
        f.respostas.append({"campo": campo, "pergunta": texto_configurado or _rotulo(campo), "resposta": _valor(valor)[:500],
                            **({"generico": True} if not texto_configurado and _generico(campo) else {})})
    # Campo com o nome padrão da Inlead ("Opcoes? Sim") só confunde quando o quiz tem perguntas com nome: sai. Num quiz
    # sem nome em nada ele fica, dizendo que a pergunta não tem nome.
    if any(not r.get("generico") for r in f.respostas):
        f.respostas = [r for r in f.respostas if not r.get("generico")]
    for r in f.respostas:
        if r.pop("generico", None):
            r["pergunta"] = "Resposta numa pergunta sem nome no quiz:"
    return f


def chave_do_lead(f: Formulario) -> str:
    """Para o "o mesmo lead nunca começa duas conversas": o code da Inlead ou, sem ele, o telefone do dia."""
    if f.code:
        return f.code
    dia = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return "sem-code:" + hashlib.sha256(f"{f.telefone}:{dia}".encode()).hexdigest()[:16]


def linhas_das_respostas(f: Formulario) -> list[str]:
    linhas = [f"- {r['pergunta']} {r['resposta']}" for r in f.respostas]
    if f.localizacao:
        linhas.append(f"- Cidade: {f.localizacao}")
    return linhas


def texto_para_ia(f: Formulario, marca: str = MARCA_FORMULARIO) -> str:
    """A 1ª "fala" do lead que a IA lê: a marca + nome + respostas."""
    linhas = [marca]
    if f.nome:
        linhas.append(f"Nome informado: {f.nome}")
    linhas += linhas_das_respostas(f) or ["(o formulário não trouxe respostas além do contato)"]
    return "\n".join(linhas)


def nota_para_equipe(f: Formulario, nome_link: str | None) -> str:
    """Nota interna no atendimento: o que o lead preencheu."""
    linhas = [f"📝 Lead do formulário Inlead{f' ({nome_link})' if nome_link else ''}. A IA começou a conversa.", ""]
    if f.nome:
        linhas.append(f"👤 Nome: {f.nome}")
    if f.telefone_bruto:
        linhas.append(f"📞 WhatsApp informado: {f.telefone_bruto}")
    if f.email:
        linhas.append(f"✉️ E-mail: {f.email}")
    if f.localizacao:
        linhas.append(f"📍 Cidade: {f.localizacao}")
    if f.pontuacao not in (None, ""):
        linhas.append(f"🏁 Pontuação no quiz: {f.pontuacao}")
    if f.respostas:
        linhas += ["", "Respostas do quiz:"] + [f"- {r['pergunta']} {r['resposta']}" for r in f.respostas]
    if f.code:
        linhas += ["", f"ref. Inlead: {f.code}"]
    return "\n".join(linhas)


def etapa_final(corpo: dict[str, Any], campo_final: str | None) -> bool:
    """É o POST do fim do quiz? Sem campo configurado (vazio) todo POST vale."""
    campo = (campo_final if campo_final is not None else CAMPO_FINAL_PADRAO).strip()
    if not campo:
        return True
    valor = achatar(corpo).get(campo)
    return valor not in (None, "")


# ----------------------------------------------------------------------------- banco
_COLUNAS_LINK = """l.id, l.id_escritorio, l.id_agente, l.nome, l.ativo, l.campo_final, l.perguntas, l.criado_em,
                   l.id_canal as id_canal_link, l.modelo, c.id as id_canal,
                   l.atualizado_em, a.nome as nome_agente, a.situacao as situacao_agente, a.modo as modo_agente,
                   c.numero_normalizado as numero_canal, c.tipo as tipo_canal,
                   (select count(*)::int from agentesia_inlead_recebidos r where r.id_link = l.id) as recebidos,
                   (select count(*)::int from agentesia_inlead_recebidos r where r.id_link = l.id
                      and r.situacao = 'iniciado') as iniciados,
                   (select count(*)::int from agentesia_inlead_recebidos r where r.id_link = l.id
                      and r.texto_ia is not null and r.situacao in ('modelo_enviado', 'iniciado')) as modelos_enviados,
                   (select count(*)::int from agentesia_inlead_recebidos r where r.id_link = l.id
                      and r.texto_ia is not null and r.situacao = 'iniciado') as responderam_modelo,
                   (select max(r.recebido_em) from agentesia_inlead_recebidos r where r.id_link = l.id) as ultimo_em"""
_DE_LINK = """ from agentesia_inlead_links l left join agentesia_agentes a on a.id = l.id_agente
               left join agentesia_canais c on c.id = coalesce(l.id_canal, a.id_canal)"""


def _dict(linha: Any) -> dict[str, Any]:
    d = dict(linha)
    for k, v in list(d.items()):
        if isinstance(v, uuid.UUID):
            d[k] = str(v)
        elif isinstance(v, datetime):
            d[k] = v.isoformat()
        elif k in ("perguntas", "respostas", "modelo") and isinstance(v, str):
            try:
                d[k] = json.loads(v)
            except ValueError:
                d[k] = {}
    return d


async def links(pool: Any, id_escritorio: str) -> list[dict[str, Any]]:
    linhas = await pool.fetch(f"select {_COLUNAS_LINK} {_DE_LINK} where l.id_escritorio = $1::uuid order by l.criado_em",
                              id_escritorio)
    return [{**_dict(l), "url": url_do_link(str(l["id"]))} for l in linhas]


async def link(pool: Any, id_link: str) -> dict[str, Any] | None:
    if not _UUID.fullmatch(id_link or ""):
        return None
    l = await pool.fetchrow(f"select {_COLUNAS_LINK} {_DE_LINK} where l.id = $1::uuid", id_link)
    return _dict(l) if l else None


async def recebidos(pool: Any, id_escritorio: str, limite: int = 30) -> list[dict[str, Any]]:
    linhas = await pool.fetch(
        """select r.id, r.id_link, r.code, r.nome, r.telefone, r.situacao, r.detalhe, r.id_lead, r.recebido_em,
                  r.respostas, l.nome as nome_link, (r.texto_ia is not null) as pela_mensagem_aprovada,
                  e.codigo as etapa, ld.estado as estado_lead, ld.motivo_estado,
                  ld.ultima_mensagem_lead_em, ld.ultima_resposta_ia_em
             from agentesia_inlead_recebidos r join agentesia_inlead_links l on l.id = r.id_link
             left join agentesia_leads ld on ld.id = r.id_lead
             left join agentesia_agente_etapas e on e.id = ld.id_etapa
            where r.id_escritorio = $1::uuid order by r.recebido_em desc limit $2""", id_escritorio, limite)
    return [_dict(l) for l in linhas]


FALHA_AO_INICIAR = "Falha interna ao iniciar a conversa (registrada no log)."


async def _registrar(pool: Any, ln: dict[str, Any], f: Formulario, corpo: dict[str, Any], situacao: str,
                     detalhe: str | None = None) -> str | None:
    """Uma linha por lead do link (unique id_link + code). None = o mesmo lead já chegou (repetido).
    O reenvio do mesmo lead vale quando a 1ª vez caiu antes de a conversa começar: falha interna ou servidor que morreu
    no meio ('recebido' ou 'iniciado' há mais de 2 min sem ninguém ter falado: nem a IA com entrega, nem o lead, nem a
    equipe). Com um turno da IA em andamento espera por ele. Antes ele caía em "repetido" e o lead do formulário nunca era chamado."""
    return await pool.fetchval(
        """insert into agentesia_inlead_recebidos (id_link, id_escritorio, code, nome, telefone, respostas, payload,
                                                   situacao, detalhe)
           values ($1::uuid, $2::uuid, $3, $4, $5, $6::jsonb, $7::jsonb, $8, $9)
           on conflict (id_link, code) do update set situacao = excluded.situacao, detalhe = excluded.detalhe,
             recebido_em = now()
             where ((agentesia_inlead_recebidos.situacao = 'erro' and agentesia_inlead_recebidos.detalhe = $10)
                or (agentesia_inlead_recebidos.situacao in ('recebido', 'iniciado')
                    and agentesia_inlead_recebidos.recebido_em < now() - interval '2 minutes'
                    and not exists (select 1 from agentesia_mensagens m
                                     where m.id_lead = agentesia_inlead_recebidos.id_lead
                                       and m.id_externo is distinct from 'inlead:' || agentesia_inlead_recebidos.id::text
                                       and not (m.autor = 'ia' and m.situacao_envio = 'falhou'))))
               and not exists (select 1 from agentesia_turnos t where t.id_lead = agentesia_inlead_recebidos.id_lead
                                  and t.situacao = 'processando')
           returning id::text""",
        ln["id"], ln["id_escritorio"], chave_do_lead(f), f.nome, f.telefone,
        json.dumps(f.respostas, ensure_ascii=False), json.dumps(corpo, ensure_ascii=False, default=str)[:20000],
        situacao, detalhe, FALHA_AO_INICIAR)


async def _marcar(pool: Any, id_recebido: str, situacao: str, detalhe: str | None = None,
                  id_lead: str | None = None, nota: str | None = None, texto_ia: str | None = None) -> None:
    await pool.execute(
        """update agentesia_inlead_recebidos set situacao = $2, detalhe = $3, id_lead = coalesce($4::uuid, id_lead),
                  nota = coalesce($5, nota), texto_ia = coalesce($6, texto_ia)
            where id = $1::uuid""", id_recebido, situacao, detalhe, id_lead, nota, texto_ia)


async def formulario_aguardando(pool: Any, id_lead: str) -> dict[str, Any] | None:
    """Número oficial: o formulário do lead que recebeu a mensagem aprovada e ainda não respondeu (o lead respondeu
    agora: as respostas entram na memória antes da resposta dele)."""
    linha = await pool.fetchrow(
        """select id::text, texto_ia, recebido_em from agentesia_inlead_recebidos
            where id_lead = $1::uuid and situacao = 'modelo_enviado' and texto_ia is not null
              and recebido_em > now() - interval '30 days'
            order by recebido_em desc limit 1""", id_lead)
    return dict(linha) if linha else None


MARCA_OUTRO_NUMERO = ("[Formulário do quiz preenchido pelo lead (Inlead) minutos antes, com outro telefone: é a mesma pessoa, que "
                      "agora escreveu deste número. As respostas abaixo valem como já respondidas: não pergunte de novo. "
                      "Diga em poucas palavras que recebeu as respostas do formulário e siga com a próxima pergunta que "
                      "falta; o que estiver vago, confirme numa pergunta curta.]")


def mesma_pessoa(nome_quiz: str | None, nome_contato: str | None) -> bool:
    """Nome e primeiro sobrenome iguais, sem contar acento e maiúscula. Só o primeiro nome não basta."""
    a, b = (re.findall(r"[a-z]{2,}", unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().lower())
            for n in (nome_quiz, nome_contato))
    return len(a) > 1 and len(b) > 1 and a[:2] == b[:2]


async def formulario_de_outro_numero(pool: Any, id_escritorio: str, id_lead: str, nome: str) -> dict[str, Any] | None:
    """Quiz de até 1 h atrás, da mesma pessoa, num telefone que nunca escreveu. Dois quizzes que servem: nenhum."""
    linhas = await pool.fetch(
        """select r.id::text, r.nome, r.nota, r.recebido_em,
                  coalesce(r.texto_ia, (select m.texto from agentesia_mensagens m where m.id_lead = r.id_lead
                                           and m.id_externo = 'inlead:' || r.id::text limit 1)) as texto
             from agentesia_inlead_recebidos r
            where r.id_escritorio = $1::uuid and r.id_lead is not null and r.id_lead <> $2::uuid
              and r.situacao in ('iniciado', 'modelo_enviado') and r.recebido_em > now() - interval '1 hour'
              and not exists (select 1 from agentesia_mensagens x where x.id_lead = r.id_lead and x.autor = 'lead'
                                 and coalesce(x.id_externo, '') not like 'inlead:%')""", str(id_escritorio), str(id_lead))
    servem = [l for l in linhas if l["texto"] and mesma_pessoa(l["nome"], nome)]
    if len(servem) != 1:
        return None
    respostas = servem[0]["texto"].split("]\n", 1)[-1]
    return {**dict(servem[0]), "texto": f"{MARCA_OUTRO_NUMERO}\n{respostas}"}


async def nota_pendente(pool: Any, id_lead: str) -> tuple[str, str] | None:
    """(id do recebido, texto) da nota do formulário que ainda não foi para o atendimento deste lead."""
    linha = await pool.fetchrow(
        """select id::text, nota from agentesia_inlead_recebidos
            where id_lead = $1::uuid and nota is not null and nota_enviada_em is null
            order by recebido_em desc limit 1""", id_lead)
    return (linha["id"], linha["nota"]) if linha else None


async def lead_novo_da_inlead(pool: Any, id_recebido: str) -> bool:
    """O recebido abriu um lead novo (card e etiqueta SDR saem com o atendimento). 'Já era lead' só ganha a nota."""
    return (await pool.fetchval("select situacao from agentesia_inlead_recebidos where id = $1::uuid", id_recebido)) \
        in ("iniciado", "modelo_enviado")


async def nota_enviada(pool: Any, id_recebido: str) -> None:
    await pool.execute("update agentesia_inlead_recebidos set nota_enviada_em = now() where id = $1::uuid", id_recebido)


async def abre_atendimento(pool: Any, id_lead: str) -> bool:
    """O lead veio da Inlead e ainda espera a IA começar (pode abrir o atendimento pela 1ª parte da resposta)."""
    return bool(await pool.fetchval(
        """select exists (select 1 from agentesia_inlead_recebidos
                           where id_lead = $1::uuid and recebido_em > now() - interval '7 days'
                             -- 'recebido' com lead = reenvio em andamento; 'erro' = a recepção caiu e a varredura retomou
                             and (situacao in ('iniciado', 'recebido') or (situacao = 'erro' and detalhe = $2)))""",
        id_lead, FALHA_AO_INICIAR))


async def ligar_lead(pool: Any, id_externo: str, id_lead: str) -> None:
    """Liga o lead ao quiz ANTES de a mensagem do formulário ser gravada: se a recepção cair dali em diante, o turno da
    varredura já consegue abrir o atendimento (abre_atendimento). id_externo = 'inlead:<id do recebido>'."""
    await pool.execute("update agentesia_inlead_recebidos set id_lead = $2::uuid where id = $1::uuid",
                       id_externo.removeprefix("inlead:"), id_lead)


async def comecou(pool: Any, id_recebido: str) -> None:
    """O atendimento abriu: a recepção que tinha caído ('erro') passa a 'iniciado' (card, etiqueta e tela)."""
    await pool.execute("""update agentesia_inlead_recebidos set situacao = 'iniciado', detalhe = null
                           where id = $1::uuid and situacao = 'erro' and detalhe = $2""", id_recebido, FALHA_AO_INICIAR)


# ----------------------------------------------------------------------------- recepção
async def _contato_nao_autorizado(pool: Any, id_agente: Any, f: Formulario) -> bool:
    """Só o BPC TOD (27/12): o quiz dele pede autorização de contato, e quem marca "não" não é chamado."""
    from app.cerebro import bpc_tod

    if bpc_tod.autoriza_contato(f.respostas):
        return False
    config = await pool.fetchval("select config from agentesia_agentes where id = $1::uuid", id_agente)
    return bpc_tod.e_tod(json.loads(config) if isinstance(config, str) else config)


async def receber(atendimento: Any, pool: Any, id_link: str, corpo: dict[str, Any],
                  helena_por_token: Any = None) -> dict[str, Any]:
    """Um POST da Inlead no link `id_link` (segredo já conferido). Responde rápido; a IA roda em segundo plano."""
    from app.canal.helena import Evento

    ln = await link(pool, id_link)
    if not ln:
        return {"feito": "ignorado", "motivo": "link_inexistente"}
    if not ln["ativo"]:
        return {"feito": "ignorado", "motivo": "link_desligado"}
    from app.gestao import desabilitar_conta
    if ln.get("id_escritorio") and await desabilitar_conta.conta_encerrada(pool, str(ln["id_escritorio"])):
        return {"feito": "ignorado", "motivo": "conta_desabilitada"}
    if not etapa_final(corpo, ln.get("campo_final")):
        return {"feito": "ignorado", "motivo": "etapa_intermediaria"}
    f = ler_formulario(corpo, ln.get("perguntas") or {})
    if not f.telefone or len(f.telefone) < 12:
        await _registrar(pool, ln, f, corpo, "sem_telefone", "O formulário não trouxe um WhatsApp válido.")
        return {"feito": "ignorado", "motivo": "sem_telefone"}
    id_recebido = await _registrar(pool, ln, f, corpo, "recebido")
    if id_recebido is None:
        return {"feito": "ignorado", "motivo": "repetido"}

    async def falhou(motivo: str, texto: str) -> dict[str, Any]:
        await _marcar(pool, id_recebido, motivo, texto)
        return {"feito": "ignorado", "motivo": motivo, "id_recebido": id_recebido}

    repo = atendimento.repo
    if not ln.get("id_agente"):
        return await falhou("sem_agente", "O link não está ligado a um agente.")
    escritorio = await repo.escritorio(ln["id_escritorio"])
    agente_linha = await pool.fetchrow("select id_canal, situacao from agentesia_agentes where id = $1::uuid", ln["id_agente"])
    if not escritorio or not agente_linha:
        return await falhou("sem_agente", "O agente do link não existe mais.")
    # Agente com vários números (031): o link diz por qual número o lead é atendido; sem escolha (ou se o número saiu
    # do agente), o principal.
    id_canal = await _numero_do_link(pool, ln, agente_linha["id_canal"])
    if not id_canal:
        return await falhou("sem_agente", "O agente do link está sem número.")
    canal = await repo.canal(str(id_canal))
    if not canal or not canal.ativo:
        return await falhou("sem_numero", "O número do agente está desconectado.")
    modelo = ln.get("modelo") if isinstance(ln.get("modelo"), dict) else None
    if canal.tipo == "oficial" and not (modelo and modelo.get("id")):
        return await falhou("sem_modelo", "Número oficial (API da Meta) só começa conversa com mensagem aprovada: "
                                          "escolha a mensagem no link (Integrações › Inlead).")
    if f.telefone == canal.numero_normalizado:
        return await falhou("ignorado", "O telefone do formulário é o próprio número do escritório.")
    if await _contato_nao_autorizado(pool, ln["id_agente"], f):
        return await falhou("ignorado", "O lead não autorizou o contato no formulário: a IA não começou a conversa.")
    # Dono, 17/12: todo lead do formulário ganha a etiqueta 📝Formulário (para filtrar), aconteça o que acontecer depois
    # (agente pausado, modo teste, já era lead, número oficial).
    _soltar(_etiquetar(atendimento, escritorio, f, helena_por_token))
    agente = await repo.agente_do_canal(canal.id)
    if agente is None or str(agente.id) != str(ln["id_agente"]) or agente.situacao != "ativo" \
            or escritorio.ia_desligada or escritorio.situacao != "ativo":
        # Sem começar: o lead criado agora ficaria sem resposta (a mensagem envelhece e a IA não fala fora de hora).
        return await falhou("agente_pausado", "O agente do link está pausado (ou a IA está desligada no escritório): "
                                              "a IA não começou a conversa. Religue o agente para os próximos leads.")
    if atendimento._fora_do_teste(escritorio, agente, _LeadDoTeste(f.telefone)):
        # Agente em teste: quem não está na lista de teste ficaria com a IA desligada de vez (pipeline, 07/12).
        return await falhou("fora_do_teste", "O agente está em modo teste e este número não está na lista de teste: "
                                             "a IA não começou a conversa.")

    # Reenvio de um quiz cuja 1ª vez caiu depois de gravar a mensagem do formulário. Só conta como conversa começada se uma
    # fala da IA chegou ao lead; senão a mensagem do quiz volta para a fila e a recepção segue como na 1ª vez.
    antes = await pool.fetchrow(
        """select q.id, q.id_lead::text as id_lead,
                  exists (select 1 from agentesia_mensagens m where m.id_lead = q.id_lead and m.autor = 'ia'
                            and m.situacao_envio is distinct from 'falhou') as ia_falou
             from agentesia_mensagens q where q.id_escritorio = $1::uuid and q.id_externo = $2""",
        escritorio.id, f"inlead:{id_recebido}")
    if antes and antes["ia_falou"]:
        await _marcar(pool, id_recebido, "iniciado", None, id_lead=antes["id_lead"])
        return {"feito": "iniciado", "id_recebido": id_recebido, "id_lead": antes["id_lead"], "pipeline": "ja_comecou"}
    if antes:
        await pool.execute("update agentesia_mensagens set id_turno = null where id = $1", antes["id"])

    # Já é lead neste número (já conversou): não começa conversa nova; nota com as respostas, se houver atendimento.
    existente = await pool.fetchrow(
        # 18/12 (Sousa & Costa, Givanilde): lead importado do n8n (sem mensagens no nosso banco), em Closer e com a IA
        # desligada pela equipe recebeu a mensagem aprovada como se fosse novo. Já era lead também quem veio do n8n,
        # quem está pausado/arquivado ou fora da 1ª etapa, e o lead em outro número do mesmo agente (031).
        """select l.id::text as id, l.id_sessao_helena,
                  exists (select 1 from agentesia_mensagens m where m.id_lead = l.id and m.autor in ('lead', 'ia', 'humano')
                            -- a do próprio quiz (1ª vez que caiu) e a fala da IA que não chegou não são conversa
                            and m.id_externo is distinct from $5 and not (m.autor = 'ia' and m.situacao_envio = 'falhou'))
                  or coalesce(l.origem->>'importado_de', '') <> ''
                  or l.estado <> 'ativo'
                  or coalesce((select not e.principal from agentesia_agente_etapas e where e.id = l.id_etapa), false)
                    as conversou
             from agentesia_leads l join agentesia_contatos ct on ct.id = l.id_contato
            where (l.id_canal = $1::uuid
                   or l.id_canal in (select v.id_canal from agentesia_v_agente_canais v where v.id_agente = $4::uuid))
              and ct.id_escritorio = $2::uuid
              and ct.telefone_normalizado = any($3::text[])
            order by (l.id_canal = $1::uuid) desc, l.criado_em desc limit 1""",
        canal.id, escritorio.id, _com_e_sem_nono(f.telefone), str(agente.id), f"inlead:{id_recebido}")
    nota = nota_para_equipe(f, ln.get("nome"))
    if existente and existente["conversou"]:
        await _marcar(pool, id_recebido, "ja_era_lead", "Já conversava com o escritório: a IA não abriu conversa nova.",
                      id_lead=existente["id"], nota=nota.replace("A IA começou a conversa.", "O lead já conversava com o escritório."))
        if existente["id_sessao_helena"]:
            _soltar(_nota_agora(atendimento, escritorio, existente["id"], existente["id_sessao_helena"]))
        await _card_se_faltar(atendimento, pool, escritorio, agente, existente["id"])
        return {"feito": "ja_era_lead", "id_recebido": id_recebido, "id_lead": existente["id"]}

    if canal.tipo == "oficial":
        return await _comecar_pelo_modelo(atendimento, pool, ln, escritorio, agente, canal, f, id_recebido, nota,
                                          modelo, helena_por_token)

    await _marcar(pool, id_recebido, "iniciado", None, nota=nota)
    agora = datetime.now(timezone.utc)
    evento = Evento(classe="lead", id_externo=f"inlead:{id_recebido}", numero_canal=canal.numero_normalizado,
                    numero_lead=f.telefone, tipo="texto", texto=texto_para_ia(f), enviada_em=agora,
                    nome_contato=f.nome, origem={"fonte": "inlead", "meio": "formulario",
                                                 "formulario": ln.get("nome") or "Inlead", "primeiro_em": agora.isoformat()})
    try:
        resultado = await atendimento._receber_do_escritorio(escritorio, evento)
    except Exception:
        log.exception("falha ao iniciar o lead da Inlead %s", id_recebido)
        await _marcar(pool, id_recebido, "erro", FALHA_AO_INICIAR)
        raise
    id_lead = resultado.get("id_lead")
    if id_lead:
        await _marcar(pool, id_recebido, "iniciado", _detalhe_do_resultado(resultado), id_lead=id_lead)
    # Contato na Central com o nome do formulário e a etiqueta 📝Formulário (extra: nunca derruba a recepção).
    return {"feito": "iniciado", "id_recebido": id_recebido, "id_lead": id_lead, "pipeline": resultado.get("feito")}


async def _numero_do_link(pool: Any, ln: dict[str, Any], principal: Any) -> str | None:
    escolhido = ln.get("id_canal_link")
    if escolhido and await pool.fetchval(
            """select exists (select 1 from agentesia_v_agente_canais
                               where id_agente = $1::uuid and id_canal = $2::uuid)""", ln["id_agente"], escolhido):
        return str(escolhido)
    return str(principal) if principal else None


_VARIAVEL_NO_TEXTO = re.compile(r"\[\s*([A-Za-zÀ-ÿ0-9_ ]{1,30}?)\s*\]|\{\{\s*([^{}]{1,30}?)\s*\}\}")


def parametros_declarados(modelo: dict[str, Any]) -> list[str]:
    """Os parâmetros que a Helena informou e, além deles, as variáveis escritas no texto (*[NOME]*, {{1}}): 17/12, a
    mensagem do Sousa & Costa ("Olá, *[NOME]* tudo bem?...") pode vir sem a lista de parâmetros, e o n8n sempre mandava
    parameters {NOME: nome}. Sem isso o lead receberia o "[NOME]" cru."""
    nomes: list[str] = []
    for nome in [*(modelo.get("parametros") or []),
                 *(a or b for a, b in _VARIAVEL_NO_TEXTO.findall(str(modelo.get("texto") or "")))]:
        nome = str(nome).strip().strip("[]{}").strip()      # a Helena devolve "[NOME]"; o envio usa NOME (como o n8n)
        if nome and nome.lower() not in {n.lower() for n in nomes}:
            nomes.append(nome)
    return nomes


def texto_do_modelo(modelo: dict[str, Any], parametros: dict[str, str]) -> str:
    """O texto da mensagem aprovada como o lead recebeu ({{NOME}}, [NOME] e {{1}} trocados pelo valor enviado)."""
    texto = str(modelo.get("texto") or modelo.get("nome") or "")
    for nome, valor in parametros.items():
        texto = re.sub(r"\{\{\s*" + re.escape(nome) + r"\s*\}\}|\[" + re.escape(nome) + r"\]", valor, texto,
                       flags=re.IGNORECASE)
    return texto


async def _comecar_pelo_modelo(atendimento: Any, pool: Any, ln: dict[str, Any], escritorio: Any, agente: Any,
                               canal: Any, f: Formulario, id_recebido: str, nota: str, modelo: dict[str, Any],
                               helena_por_token: Any) -> dict[str, Any]:
    """Número oficial (17/12, Sousa & Costa, como o fluxo do n8n): a conversa começa pela mensagem aprovada escolhida
    no link, com o nome do lead. O lead, o card, a etiqueta, a nota e o follow-up saem agora; as respostas do quiz
    ficam guardadas e entram na memória quando o lead responder (pipeline: _formulario_do_modelo). A IA não fala antes
    disso: no oficial ela só pode escrever dentro das 24 h abertas pela resposta do lead."""
    from app.followup import regras

    repo = atendimento.repo
    agora = datetime.now(timezone.utc)
    lead = await repo.achar_ou_criar_lead(escritorio=escritorio, canal=canal, agente=agente, telefone=f.telefone,
                                          id_sessao=None, nome=f.nome)
    await atendimento._gravar_origem(escritorio, lead, {"fonte": "inlead", "meio": "formulario",
                                                         "formulario": ln.get("nome") or "Inlead",
                                                         "primeiro_em": agora.isoformat()})
    nota_modelo = nota.replace("A IA começou a conversa.",
                               "A conversa começou pela mensagem aprovada; a IA segue quando o lead responder.")
    await _marcar(pool, id_recebido, "modelo_enviado", None, id_lead=lead.id, nota=nota_modelo,
                  texto_ia=texto_para_ia(f, MARCA_FORMULARIO_MODELO))
    token = await atendimento._token_helena(escritorio)
    if not token or atendimento.helena is None:
        await _marcar(pool, id_recebido, "erro", "Sem acesso à Central (token da Helena) para mandar a mensagem aprovada.")
        return {"feito": "ignorado", "motivo": "sem_token", "id_recebido": id_recebido, "id_lead": lead.id}
    primeiro_nome = (f.nome or "").split()[0].title() if (f.nome or "").split() else ""
    parametros = regras.parametros_do_modelo(parametros_declarados(modelo), primeiro_nome)
    try:
        id_msg = await atendimento._abrir_atendimento(escritorio, agente, lead, canal, token, None, None,
                                                      id_modelo=str(modelo["id"]), parametros=parametros)
    except Exception as falha:                       # noqa: BLE001  modelo pausado, número fora do ar etc.
        log.warning("a mensagem aprovada da Inlead não saiu (%s): %s", id_recebido, falha)
        await _marcar(pool, id_recebido, "erro", f"A mensagem aprovada não saiu: {str(falha)[:200]}")
        return {"feito": "ignorado", "motivo": "modelo_falhou", "id_recebido": id_recebido, "id_lead": lead.id}
    await repo.gravar_mensagem(lead=lead, autor="ia", tipo="texto",
                               texto=f"[mensagem aprovada] {texto_do_modelo(modelo, parametros)}", texto_extraido=None,
                               url_midia=None, enviada_em=agora, id_externo=id_msg, situacao_envio="enviada")
    try:                                             # sem resposta, o follow-up do número oficial segue a cadência
        await repo.agendar_followup(lead.id, agora)
    except Exception:                                # noqa: BLE001
        log.warning("não agendou o follow-up do lead da Inlead %s", lead.id, exc_info=True)
    return {"feito": "modelo_enviado", "id_recebido": id_recebido, "id_lead": lead.id}


@dataclass
class _LeadDoTeste:
    telefone: str


def _com_e_sem_nono(telefone: str) -> list[str]:
    """5531994498635 e 553194498635: dados antigos guardaram o celular sem o nono dígito."""
    saida = [telefone]
    if telefone.startswith("55") and len(telefone) == 13 and telefone[4] == "9":
        saida.append(telefone[:4] + telefone[5:])
    return saida


def _detalhe_do_resultado(resultado: dict[str, Any]) -> str | None:
    if resultado.get("feito") == "agendado":
        return None
    motivo = resultado.get("motivo")
    return f"A IA não respondeu na hora ({motivo})." if motivo else None


async def _card_se_faltar(atendimento: Any, pool: Any, escritorio: Any, agente: Any, id_lead: str) -> None:
    """Dono, 17/12: lead do formulário sempre tem card. Quem já era lead e ficou sem card (ex.: chegou antes do CRM ligado)
    ganha o card na coluna SDR e a etiqueta SDR, pela fila (que não repete). Nunca derruba a recepção."""
    try:
        if await pool.fetchval("select exists (select 1 from agentesia_crm_cards where id_lead = $1::uuid)", id_lead):
            return
        from app import automacoes
        acoes, problema = automacoes.acoes_do_lead_novo(agente.config, await atendimento.repo.config_crm(escritorio.id),
                                                        id_lead=id_lead)
        if acoes:
            # Chave própria: as do lead novo (":lead_novo:card") podem já ter rodado sem deixar card.
            acoes = [{**a, "chave_unica": f"{a['chave_unica']}:inlead"} for a in acoes]
            await atendimento.repo.enfileirar_acoes(id_escritorio=escritorio.id, id_lead=id_lead, id_turno=None, acoes=acoes)
        elif problema:
            await atendimento._evento(escritorio.id, id_lead, None, "card_nao_criado", "aviso", "cadastro",
                                      "Card do lead do formulário (Inlead) não foi criado no CRM: " + problema)
    except Exception:
        log.warning("não deu para conferir o card do lead da Inlead %s", id_lead, exc_info=True)


async def _etiquetar(atendimento: Any, escritorio: Any, f: Formulario, helena_por_token: Any) -> None:
    try:
        from app.canal.helena_conta import HelenaConta
        token = await atendimento._token_helena(escritorio)
        if not token:
            return
        cliente = atendimento.helena
        if helena_por_token:
            conta = helena_por_token(token)
        elif cliente is not None:                    # mesmo endereço e conexão do envio da IA (o .env e os testes)
            conta = HelenaConta(token, url_base=cliente._url, http=cliente._http)
        else:
            return
        await conta.contato_com_etiqueta(telefone=f.telefone, nome=f.nome, etiquetas=[ETIQUETA_FORMULARIO])
    except Exception as falha:
        log.warning("não deu para etiquetar o contato da Inlead %s", f.code, exc_info=True)
        try:
            await atendimento._evento(escritorio.id, None, None, "acao_falhou_etiquetar", "aviso", "cadastro",
                                      f"Etiqueta {ETIQUETA_FORMULARIO} não entrou no contato do formulário "
                                      f"({f.nome or f.telefone}): {str(falha)[:200]}")
        except Exception:
            pass


async def _nota_agora(atendimento: Any, escritorio: Any, id_lead: str, id_sessao: str) -> None:
    try:
        pool = atendimento.repo._pool
        pendente = await nota_pendente(pool, id_lead)
        token = await atendimento._token_helena(escritorio)
        if pendente and token and atendimento.helena is not None:
            await atendimento.helena.nota(token=token, id_sessao=id_sessao, texto=pendente[1])
            await nota_enviada(pool, pendente[0])
    except Exception:
        log.warning("não deu para pôr a nota do formulário no lead %s", id_lead, exc_info=True)
