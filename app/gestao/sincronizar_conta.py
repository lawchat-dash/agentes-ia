"""Sincronizar a conta da Helena: copia para agentesia_helena_recursos o que existe na conta (canais, painéis, colunas,
etiquetas, equipes e usuários) e marca o que sumiu. Também cria as etiquetas padrão no onboarding.

A cópia serve para conferir as automações e para as telas não chamarem a Helena a cada abertura. Nunca é fonte de ação:
quem age na Helena (mover card, etiquetar, transferir) usa o id da configuração e a própria Helena confere.

Usa os métodos de leitura de `HelenaConta` (app/canal/helena_conta.py). O que falta lá (lista de usuários e criar
etiqueta) é feito aqui pelo mesmo cliente HTTP (`HelenaConta._pedir`), sem mexer no módulo do canal.
Usuário: só id e nome. E-mail e telefone de pessoas não entram na cópia.

Precisa da migração 006 (agentesia_helena_recursos, agentesia_canais.nome_exibicao/tipo_helena/sincronizado_em,
agentesia_escritorios.sincronizado_em).
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from app.canal.helena import normalizar_telefone
from app.canal.helena_conta import ErroHelenaApi, HelenaConta

TIPOS = ("canal", "painel", "coluna", "etiqueta", "equipe", "usuario")

# Etiquetas que as automações e o liga/desliga da IA usam: nomes e cores do fluxo n8n de admin do Weaver
# ("ativar_criarcrm_criaretiqueta_criarwebhook"). Se a Helena recusar a cor, cria sem cor.
ETIQUETAS_PADRAO: list[tuple[str, str]] = [
    ("✅ Contrato Assinado", "GREEN_600"),
    ("✍️ Etapa de Assinatura", "YELLOW_400"),
    ("📄 Contrato em Elaboração", "YELLOW_600"),
    ("🛒 Comercial", "PURPLE_500"),
    ("📞 SDR", "BLUE_500"),
    ("❌ Desqualificado", "RED_300"),
    ("🤖 IA Desativada", "GRAY_600"),
    ("🙋 Análise Humana", "RED_500"),     # a IA saiu da conversa por um aviso (ia_controle.ETIQUETA_ANALISE)
    ("🔕 Nunca Respondeu", "GRAY_400"),      # lead parado depois dos follow-ups (automacoes.ETIQUETA_NUNCA_RESPONDEU)
    ("🟠 IA Pausada", "ORANGE_500"),         # a equipe falou e a IA está pausada (ia_controle.ETIQUETA_PAUSADA)
    ("🤷 Engano", "GRAY_400"),               # o lead disse que foi engano: a IA não responde (automacoes.ETIQUETA_ENGANO)
]

# Equipe (departamento) que o n8n cria para a IA: POST core/v1/department {"name", "isDefault": true}.
EQUIPE_IA = "🤖 Comercial IA"

# Painel padrão do Weaver ("🤖 CRM COMERCIAL IA"): 6 etapas por tipo. A API pública NÃO cria painel (o n8n usa a API
# interna api.wts.chat com login de usuário por código no e-mail); aqui só se escolhe um painel existente e se liga
# cada tipo a uma coluna. Ordem da busca: do nome mais específico para o mais geral (para "Contrato Assinado" não
# cair em CONTRATO).
PAINEL_PADRAO = "🤖 CRM COMERCIAL IA"
TIPOS_DE_ETAPA = ["SDR", "COMERCIAL", "CONTRATO", "AGUARDANDO_ASSINATURA", "CONTRATO_ASSINADO", "DESQUALIFICADO"]
_PALAVRAS_DO_TIPO: list[tuple[str, tuple[str, ...]]] = [
    ("CONTRATO_ASSINADO", ("contrato assinado", "assinado")),
    ("AGUARDANDO_ASSINATURA", ("aguardando assinatura", "assinatura", "assinar")),
    ("DESQUALIFICADO", ("desqualif", "perdid", "descart")),
    ("CONTRATO", ("contrato em elabora", "elabora", "contrato", "document")),
    ("COMERCIAL", ("comercial", "closer", "proposta", "negocia")),
    ("SDR", ("sdr", "novo", "entrada", "lead", "triagem")),
]


def _chave_nome(nome: Any) -> str:
    return " ".join(str(nome or "").split()).casefold()


def _sem_acento(texto: Any) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", str(texto or "").casefold()) if not unicodedata.combining(c))


def mapear_etapas(painel: dict[str, Any], escolhidas: dict[str, str] | None = None) -> dict[str, str]:
    """{tipo: id da coluna} pelos nomes das colunas do painel; `escolhidas` (da tela) vence o palpite. Cada coluna
    vale para um tipo só. Colunas que não existem no painel são ignoradas."""
    colunas = {e["id"]: _sem_acento(e.get("titulo")) for e in painel.get("etapas") or [] if e.get("id")}
    mapa = {t: c for t, c in (escolhidas or {}).items() if t in TIPOS_DE_ETAPA and c in colunas}
    usadas = set(mapa.values())
    for tipo, palavras in _PALAVRAS_DO_TIPO:
        if tipo in mapa:
            continue
        for palavra in palavras:
            achada = next((i for i, t in colunas.items() if i not in usadas and _sem_acento(palavra) in t), None)
            if achada:
                mapa[tipo] = achada
                usadas.add(achada)
                break
    return {t: mapa[t] for t in TIPOS_DE_ETAPA if t in mapa}


async def criar_equipe_ia(helena: HelenaConta, equipes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Acha (pelo nome) ou cria a equipe da IA, como o n8n (isDefault=true)."""
    equipes = equipes if equipes is not None else await helena.equipes()
    achada = next((e for e in equipes if _chave_nome(e.get("nome")) == _chave_nome(EQUIPE_IA)), None)
    if achada:
        return {**achada, "criada": False}
    dados = await helena._pedir("POST", "core/v1/department", json={"name": EQUIPE_IA, "isDefault": True}) or {}
    return {"id": dados.get("id") if isinstance(dados, dict) else None, "nome": EQUIPE_IA, "criada": True}


# ---------------------------------------------------------------------------------------------- dados da empresa
def formatar_documento(documento: Any) -> str | None:
    """CNPJ 00.000.000/0000-00 ou CPF 000.000.000-00 (como o "Arruma formato Lovable" do n8n do Weaver)."""
    if not documento:
        return None
    d = "".join(c for c in str(documento) if c.isdigit())
    if len(d) == 14:
        return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"
    if len(d) == 11:
        return f"{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}"
    return str(documento)


def _formatar_cep(cep: Any) -> str | None:
    if not cep:
        return None
    d = "".join(c for c in str(cep) if c.isdigit())
    return f"{d[:5]}-{d[5:]}" if len(d) == 8 else str(cep)


def _formatar_telefone(telefone: Any) -> str | None:
    if not telefone:
        return None
    return "".join(c for c in str(telefone).replace("|", "") if c.isdigit() or c == "+") or None


def _foto_https(url: Any) -> str | None:
    """pictureUrl da empresa: só https (a tela mostra como <img>); vazio ou outro esquema vira None."""
    from urllib.parse import urlparse
    texto = str(url or "").strip()
    if not texto or len(texto) > 2000:
        return None
    partes = urlparse(texto)
    return texto if partes.scheme == "https" and partes.netloc else None


def limpar_empresa(c: dict[str, Any]) -> dict[str, Any]:
    """Dados cadastrais DA EMPRESA (GET core/v1/company, token de parceiro): nome fantasia, razão social, CNPJ/CPF
    (cru e formatado), tipo PF/PJ, administrador (a razão social, como no Weaver), e-mail e telefone de contato da
    empresa (pedido do dono para a tela Contas), endereço, plano e recursos. Dados de pessoas (usuários) não entram."""
    endereco = c.get("address") if isinstance(c.get("address"), dict) else {}
    config = c.get("config") if isinstance(c.get("config"), dict) else {}
    recursos = config.get("resources") if isinstance(config.get("resources"), dict) else {}
    endereco = {k: endereco.get(k) for k in ("zipcode", "address1", "number", "address2", "neighborhood", "city", "state")
                if endereco.get(k) is not None}
    if endereco.get("zipcode"):
        endereco["zipcode"] = _formatar_cep(endereco["zipcode"])
    if endereco.get("state"):
        endereco["state"] = str(endereco["state"]).upper()
    return {
        "nome": c.get("name"), "razao_social": c.get("legalName"), "email_contato": c.get("email"),
        "documento": c.get("documentId"), "documento_formatado": formatar_documento(c.get("documentId")),
        "tipo_documento": c.get("documentType"),
        "tipo_pessoa": "PJ" if str(c.get("documentType") or "").upper() == "CNPJ" else ("PF" if c.get("documentType") else None),
        "administrador": c.get("legalName"),
        "telefone": _formatar_telefone(c.get("phoneNumber")),
        "ativa": bool(c.get("active", True)),
        "foto": _foto_https(c.get("pictureUrl")),
        "endereco": endereco,
        "criada_em": c.get("createdAt"),
        # Nome do campo de plano não confirmado na documentação: guarda o que vier.
        "plano": c.get("plan") or config.get("plan"),
        "recursos": {k: recursos.get(k) for k in ("includedAgents", "includedSessions") if k in recursos},
    }


async def empresa_bruta(parceiro: HelenaConta, id_conta: str) -> dict[str, Any] | None:
    """Como o sync_one do Weaver: lista as contas do parceiro (todas as páginas) e filtra pelo id."""
    todas = getattr(parceiro, "todas_as_empresas_completas", None)
    if todas is not None:
        itens = await todas()
    else:
        dados = await parceiro._pedir("GET", "core/v1/company", params={"PageSize": 100}) or {}
        itens = dados.get("items", []) if isinstance(dados, dict) else dados
    return next((c for c in itens or [] if isinstance(c, dict) and str(c.get("id")).lower() == str(id_conta).lower()), None)


async def dados_da_empresa(parceiro: HelenaConta, id_conta: str) -> dict[str, Any] | None:
    achada = await empresa_bruta(parceiro, id_conta)
    return limpar_empresa(achada) if achada else None


# ---------------------------------------------------------------------------------------------- contas (tela Contas)
def _uuid_ou_none(valor: Any) -> str | None:
    import uuid as _uuid
    try:
        return str(_uuid.UUID(str(valor)))
    except (ValueError, TypeError, AttributeError):
        return None


def empresa_cancelada(empresa: dict[str, Any]) -> bool:
    """12/12 (dono): conta cancelada na LawChat (setupStatus CANCELED no token de parceiro; 'active' continua true)."""
    return str(empresa.get("setupStatus") or "").strip().upper() in ("CANCELED", "CANCELLED")


async def encerrar_conta_cancelada(pool: Any, id_escritorio: str) -> bool:
    """Conta que virou cancelada na LawChat (dono, 12/12: "tudo que precisa para ela não funcionar"): situação
    'encerrado' (a IA não responde, sem follow-up, sem vigia, sem bônus do mês e o login do cliente é recusado), agentes
    pausados e follow-ups pendentes cancelados. Não apaga nada: voltar a conta é mudar a situação para 'ativo' e ligar os
    agentes de novo. Devolve True se encerrou agora (False se já estava encerrada)."""
    async with pool.acquire() as conexao, conexao.transaction():
        mudou = await conexao.fetchval(
            """update agentesia_escritorios set situacao = 'encerrado', atualizado_em = now()
                where id = $1::uuid and situacao <> 'encerrado' returning true""", id_escritorio)
        if not mudou:
            return False
        await conexao.execute(
            "update agentesia_agentes set situacao = 'pausado' where id_escritorio = $1::uuid and situacao = 'ativo'",
            id_escritorio)
        await conexao.execute(
            """update agentesia_followups set situacao = 'cancelado', motivo = 'conta_cancelada'
                where id_escritorio = $1::uuid and situacao in ('pendente', 'reservado')""", id_escritorio)
        await conexao.execute(
            """insert into agentesia_alteracoes (id_escritorio, tabela, id_registro, acao, resumo)
               values ($1::uuid, 'agentesia_escritorios', $1::uuid, 'conta_cancelada',
                       'Conta cancelada na LawChat: conta encerrada, agentes pausados e follow-ups cancelados')""",
            id_escritorio)
    return True


async def gravar_empresa(pool: Any, empresa: dict[str, Any], *, conta_lawchat: str | None = None) -> tuple[str, str]:
    """Upsert de uma empresa da Helena como conta (linha de agentesia_escritorios), casada por id_conta_helena.
    Atualiza nome (fantasia), dados_helena.conta e sincronizado_em; cria a que falta. Devolve (id, 'criada'|'atualizada').
    Não mexe em situação, token, agentes nem configurações de quem já existe. A conta da própria LawChat entra marcada
    (dados_helena.conta_lawchat = true) e nunca é tratada como cliente comum pela tela."""
    id_conta = _uuid_ou_none(empresa.get("id"))
    if not id_conta:
        raise ValueError("empresa sem id válido")
    conta = limpar_empresa(empresa)
    nome = (conta.get("nome") or conta.get("razao_social") or "").strip() or f"Conta {id_conta[:8]}"
    eh_lawchat = bool(conta_lawchat) and id_conta.lower() == str(conta_lawchat).strip().lower()
    extra = {"conta": conta, "conta_lawchat": eh_lawchat,
             "sync": {"situacao": "ok", "erro": None, "em": datetime.now(timezone.utc).isoformat()}}
    # 12/12 (dono): conta cancelada na LawChat não entra; a que já existe é encerrada (e fica marcada como cancelada).
    if empresa_cancelada(empresa) and not eh_lawchat:
        existente = await pool.fetchval("select id from agentesia_escritorios where id_conta_helena = $1::uuid", id_conta)
        if not existente:
            return "", "pulada"
        conta["cancelada"] = True
        await pool.execute(
            """update agentesia_escritorios set dados_helena = coalesce(dados_helena, '{}'::jsonb) || $2::jsonb,
                      sincronizado_em = now() where id = $1""",
            existente, json.dumps(extra, ensure_ascii=False, default=str))
        encerrou = await encerrar_conta_cancelada(pool, str(existente))
        return str(existente), ("encerrada" if encerrou else "cancelada")
    async with pool.acquire() as conexao, conexao.transaction():
        linha = await conexao.fetchrow(
            """insert into agentesia_escritorios (nome, id_conta_helena, situacao)
               values ($1, $2::uuid, $3)
               on conflict (id_conta_helena) do update set nome = excluded.nome, atualizado_em = now()
               returning id, (xmax = 0) as criada""",
            nome, id_conta, "ativo" if conta.get("ativa", True) else "suspenso")
        await conexao.execute(
            """update agentesia_escritorios set dados_helena = coalesce(dados_helena, '{}'::jsonb) || $2::jsonb,
                      sincronizado_em = now() where id = $1""",
            linha["id"], json.dumps(extra, ensure_ascii=False, default=str))
    return str(linha["id"]), ("criada" if linha["criada"] else "atualizada")


async def marcar_erro_sync(pool: Any, id_conta_helena: str, erro: str) -> None:
    """Webhook = 'error' na tela: a última sincronização desta conta falhou."""
    id_conta = _uuid_ou_none(id_conta_helena)
    if not id_conta:
        return
    await pool.execute(
        """update agentesia_escritorios set dados_helena = coalesce(dados_helena, '{}'::jsonb)
             || jsonb_build_object('sync', jsonb_build_object('situacao', 'erro', 'erro', $2::text, 'em', now()))
           where id_conta_helena = $1::uuid""", id_conta, erro[:300])


async def sincronizar_contas(pool: Any, empresas: list[dict[str, Any]], *, conta_lawchat: str | None = None) -> dict[str, Any]:
    """"Sincronizar com LawChat": upsert de cada empresa do token de parceiro. Uma que falha não para as outras."""
    criadas = atualizadas = puladas = 0
    encerradas: list[str] = []
    canceladas = 0
    erros: list[dict[str, Any]] = []
    for indice, empresa in enumerate(empresas):
        try:
            _, como = await gravar_empresa(pool, empresa, conta_lawchat=conta_lawchat)
            if como == "criada":
                criadas += 1
            elif como == "pulada":
                puladas += 1
            elif como == "encerrada":
                encerradas.append(str(empresa.get("name") or empresa.get("legalName") or empresa.get("id")))
            elif como == "cancelada":
                canceladas += 1
            else:
                atualizadas += 1
        except Exception as erro:                   # noqa: BLE001 — conta a falha e segue
            erros.append({"indice": indice, "id_conta_helena": empresa.get("id"), "nome": empresa.get("name"),
                          "erro": f"{type(erro).__name__}: {erro}"[:300]})
            try:
                await marcar_erro_sync(pool, str(empresa.get("id") or ""), str(erro))
            except Exception:                       # noqa: BLE001
                pass
    sumidas = await _contas_que_sairam(pool, empresas, conta_lawchat)
    encerradas += sumidas["encerradas"]
    return {"total": len(empresas), "criadas": criadas, "atualizadas": atualizadas, "com_erro": len(erros),
            "erros": erros[:20], "canceladas_puladas": puladas, "encerradas": encerradas,
            "canceladas": canceladas + len(encerradas), "fora_da_lawchat_com_ia": sumidas["com_ia"]}


async def _contas_que_sairam(pool: Any, empresas: list[dict[str, Any]], conta_lawchat: str | None) -> dict[str, list[str]]:
    """16/12 (dono, Cibelle): conta cancelada/inativa na LawChat some da lista do parceiro e ficava 'ativo' aqui para
    sempre. Conta ativa daqui que não veio na lista: sem plano e sem agente ativo, é encerrada como cancelada; com IA
    rodando, não mexe (a lista pode ter vindo incompleta) e só volta no resultado para a equipe olhar.
    Lista curta demais (menos de 5 contas) não encerra nada."""
    ids = {str(e.get("id")).lower() for e in empresas if e.get("id")}
    saida: dict[str, list[str]] = {"encerradas": [], "com_ia": []}
    if len(ids) < 5:
        return saida
    linhas = await pool.fetch(
        """select e.id, e.nome, e.id_conta_helena::text as conta,
                  exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id and a.situacao = 'ativo') as com_agente,
                  exists (select 1 from agentesia_carteiras ca where ca.id_escritorio = e.id and ca.id_plano is not null) as com_plano
             from agentesia_escritorios e
            where e.situacao = 'ativo' and e.id_conta_helena is not null
              and not coalesce((e.dados_helena->>'conta_lawchat')::boolean, false)""")
    for l in linhas:
        if l["conta"].lower() in ids or (conta_lawchat and l["conta"].lower() == str(conta_lawchat).strip().lower()):
            continue
        if l["com_agente"] or l["com_plano"]:
            saida["com_ia"].append(l["nome"])
            continue
        await pool.execute(
            """update agentesia_escritorios set dados_helena = jsonb_set(coalesce(dados_helena, '{}'::jsonb), '{conta}',
                      coalesce(dados_helena->'conta', '{}'::jsonb) || '{"cancelada": true, "fora_da_lawchat": true}'::jsonb)
                where id = $1""", l["id"])
        if await encerrar_conta_cancelada(pool, str(l["id"])):
            saida["encerradas"].append(l["nome"])
    return saida


async def salvar_dados_helena(pool: Any, id_escritorio: str, *, conta: dict[str, Any] | None = None,
                              ids: dict[str, Any] | None = None) -> bool:
    """Grava em agentesia_escritorios.dados_helena: `conta` substitui; `ids` mistura com os que já estavam."""
    import asyncpg
    try:
        if conta is not None:
            await pool.execute(
                """update agentesia_escritorios set dados_helena = coalesce(dados_helena, '{}'::jsonb)
                     || jsonb_build_object('conta', $2::jsonb) where id = $1::uuid""",
                id_escritorio, json.dumps(conta, ensure_ascii=False, default=str))
        if ids:
            await pool.execute(
                """update agentesia_escritorios set dados_helena = coalesce(dados_helena, '{}'::jsonb)
                     || jsonb_build_object('ids', coalesce(dados_helena -> 'ids', '{}'::jsonb) || $2::jsonb)
                   where id = $1::uuid""",
                id_escritorio, json.dumps(ids, ensure_ascii=False, default=str))
        return True
    except asyncpg.UndefinedColumnError:
        return False                                # banco sem a 006


async def ler_dados_helena(pool: Any, id_escritorio: str) -> dict[str, Any]:
    valor = await pool.fetchval(
        "select to_jsonb(e) -> 'dados_helena' from agentesia_escritorios e where e.id = $1::uuid", id_escritorio)
    if isinstance(valor, str):
        valor = json.loads(valor or "{}")
    return valor or {}


def ids_das_etiquetas_padrao(etiquetas: list[dict[str, Any]]) -> dict[str, str]:
    padrao = {_chave_nome(n): n for n, _ in ETIQUETAS_PADRAO}
    return {padrao[_chave_nome(e.get("nome"))]: e["id"] for e in etiquetas
            if e.get("id") and _chave_nome(e.get("nome")) in padrao}


# ---------------------------------------------------------------------------------------------- leituras que faltam
async def usuarios(helena: HelenaConta) -> list[dict[str, Any]]:
    """Usuários (atendentes) da conta para a cópia: só id e nome (e-mail fica de fora da cópia). A lista completa,
    página a página e com timeout curto, vem de usuarios_helena.listar e segue em "_usuario" para alimentar
    agentesia_usuarios (usuarios_helena.sincronizar)."""
    from app.gestao import usuarios_helena
    return _recursos_de("usuario", await usuarios_helena.listar(helena))["usuario"]


async def criar_etiqueta(helena: HelenaConta, nome: str, cor: str | None) -> dict[str, Any]:
    """`POST core/v1/tag` com name e color. Se a cor for recusada (400), tenta sem cor."""
    try:
        dados = await helena._pedir("POST", "core/v1/tag", json={"name": nome, **({"color": cor} if cor else {})})
    except ErroHelenaApi as erro:
        if erro.status == 409 or (erro.status == 500 and not cor):
            # A Helena responde 500 ao criar uma etiqueta que já existe (e às vezes ela não volta na listagem).
            return {"id": None, "nome": nome, "cor": cor, "ja_existia": True}
        if not cor or erro.status not in (400, 500):
            raise
        # 14/12: cor que a conta não aceita também volta 500 (o "🙋 Análise Humana" não era criado): tenta sem cor.
        return await criar_etiqueta(helena, nome, None)
    dados = dados if isinstance(dados, dict) else {}
    return {"id": dados.get("id"), "nome": dados.get("name") or nome, "cor": dados.get("color") or cor}


async def garantir_etiquetas_padrao(helena: HelenaConta, existentes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Cria só as etiquetas padrão que ainda não existem (pelo nome, sem diferença de maiúscula/espaço)."""
    existentes = existentes if existentes is not None else await helena.etiquetas()
    nomes = {_chave_nome(e.get("nome")) for e in existentes}
    criadas, ja_existiam = [], []
    faltam = [(nome, cor) for nome, cor in ETIQUETAS_PADRAO if _chave_nome(nome) not in nomes]
    # As que faltam são criadas juntas (no máximo LEITURAS_JUNTAS de cada vez); a ordem da resposta é a da lista.
    feitas = await em_paralelo({nome: criar_etiqueta(helena, nome, cor) for nome, cor in faltam}) if faltam else {}
    for nome, _cor in ETIQUETAS_PADRAO:
        if nome not in feitas:
            ja_existiam.append(nome)
            continue
        feita = feitas[nome]
        if isinstance(feita, BaseException):
            raise feita
        (ja_existiam if feita.get("ja_existia") else criadas).append(nome if feita.get("ja_existia") else feita)
    return {"criadas": criadas, "ja_existiam": ja_existiam}


def etiquetas_padrao_faltando(existentes: list[dict[str, Any]]) -> list[str]:
    nomes = {_chave_nome(e.get("nome")) for e in existentes}
    return [nome for nome, _ in ETIQUETAS_PADRAO if _chave_nome(nome) not in nomes]


# ---------------------------------------------------------------------------------------------- leitura da conta
# Leituras independentes da LawChat vão juntas (asyncio.gather), no máximo LEITURAS_JUNTAS de cada vez. Cada uma
# continua com o tempo-limite do próprio cliente (HelenaConta: 20 s; usuários: usuarios_helena.TIMEOUT_S).
LEITURAS_JUNTAS = 4


async def em_paralelo(chamadas: dict[str, Any], limite: int = LEITURAS_JUNTAS) -> dict[str, Any]:
    """{nome: corrotina} -> {nome: resultado ou a exceção}. Uma falha não cancela as outras."""
    import asyncio
    trava = asyncio.Semaphore(max(1, limite))

    async def uma(corrotina: Any) -> Any:
        async with trava:
            return await corrotina
    nomes = list(chamadas)
    resultados = await asyncio.gather(*(uma(chamadas[n]) for n in nomes), return_exceptions=True)
    return dict(zip(nomes, resultados))


def _recursos_de(tipo: str, lido: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Lista lida da LawChat (formato de HelenaConta / usuarios_helena.listar) -> linhas da cópia."""
    if tipo == "canal":
        return {"canal": [{
            "id": c["id"], "nome": c.get("nome") or c.get("numero_formatado") or c.get("numero"),
            "dados": {"numero": c.get("numero"), "tipo": c.get("tipo"), "tipo_helena": c.get("tipo_helena"),
                      "ativo": c.get("ativo"), "provedor": c.get("provedor")},
            "_canal": c,
        } for c in lido if c.get("id")]}
    if tipo == "painel":
        return {
            "painel": [{"id": p["id"], "nome": p.get("titulo"), "dados": {"tipo": p.get("tipo"),
                                                                          "colunas": len(p.get("etapas") or [])}}
                       for p in lido if p.get("id")],
            "coluna": [{"id": e["id"], "id_pai": p["id"], "nome": e.get("titulo"), "posicao": i,
                        "dados": {"inicial": e.get("inicial"), "final": e.get("final"), "painel": p.get("titulo")}}
                       for p in lido if p.get("id")
                       for i, e in enumerate(p.get("etapas") or [], start=1) if e.get("id")],
        }
    if tipo == "etiqueta":
        return {"etiqueta": [{"id": t["id"], "nome": t.get("nome"), "dados": {"cor": t.get("cor")}}
                             for t in lido if t.get("id")]}
    if tipo == "equipe":
        return {"equipe": [{"id": d["id"], "nome": d.get("nome"), "dados": {"padrao": d.get("padrao")}}
                           for d in lido if d.get("id")]}
    return {"usuario": [{"id": u["id_usuario"], "nome": u["nome"],
                         "dados": {"id_atendente": u.get("id_atendente"),
                                   **({"disponibilidade": u["disponibilidade"]} if u.get("disponibilidade") else {}),
                                   **({} if u["ativo"] else {"inativo": True})},
                         "_usuario": u} for u in lido]}


async def ler_conta(helena: HelenaConta, ja_lidos: dict[str, Any] | None = None
                    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, str]]:
    """Lê cada tipo separado e em paralelo: se um falhar, os outros ainda entram (e o que falhou não marca nada como
    sumido). `ja_lidos` ({"canal"|"painel"|"etiqueta"|"equipe"|"usuario": lista ou ErroHelenaApi}) reaproveita o que
    o onboarding acabou de ler, sem chamar a LawChat de novo."""
    from app.gestao import usuarios_helena
    ja_lidos = dict(ja_lidos or {})
    leitores = {"canal": helena.canais, "painel": helena.paineis, "etiqueta": helena.etiquetas,
                "equipe": helena.equipes, "usuario": lambda: usuarios_helena.listar(helena)}
    faltam = {t: leitores[t]() for t in leitores if t not in ja_lidos}
    lidos = {**ja_lidos, **(await em_paralelo(faltam) if faltam else {})}
    recursos: dict[str, list[dict[str, Any]]] = {}
    erros: dict[str, str] = {}
    for tipo in leitores:                               # mesma ordem de antes
        lido = lidos[tipo]
        if isinstance(lido, ErroHelenaApi):
            erros[tipo] = lido.motivo
            if tipo == "painel":
                erros["coluna"] = lido.motivo
            continue
        if isinstance(lido, BaseException):
            raise lido
        recursos.update(_recursos_de(tipo, lido or []))
    return recursos, erros


# ---------------------------------------------------------------------------------------------- gravação
async def gravar_detalhes_canais(pool: Any, id_escritorio: str, canais: list[dict[str, Any]]) -> None:
    """Nome de exibição e tipo cru da Helena nos canais (colunas da 006). Uma ida ao banco para todos."""
    linhas = [{"id": str(c["id"]), "nome": c.get("nome") or None, "tipo": c.get("tipo_helena")}
              for c in canais if c.get("id")]
    if not linhas:
        return
    await pool.execute(
        """update agentesia_canais c set nome_exibicao = x.nome, tipo_helena = x.tipo, sincronizado_em = now()
           from jsonb_to_recordset($2::jsonb) as x(id text, nome text, tipo text)
           where c.id_escritorio = $1::uuid and c.id_canal_helena = x.id""",
        id_escritorio, json.dumps(linhas, ensure_ascii=False, default=str))


async def gravar_copia(conexao: Any, id_escritorio: str, recursos: dict[str, list[dict[str, Any]]],
                       agora: datetime) -> dict[str, dict[str, int]]:
    """Grava a cópia inteira numa ida ao banco: upsert de todos os itens (jsonb_to_recordset), marca sumido o que não
    veio nos tipos lidos e atualiza sincronizado_em. Devolve {tipo: {total, novos, sumiram}} como antes (linha a linha).
    Item repetido (mesmo tipo e id) conta uma vez; vale o último."""
    tipos = [t for t in TIPOS if t in recursos]
    if not tipos:
        return {}
    unicos: dict[tuple[str, str], dict[str, Any]] = {}
    for tipo in tipos:
        for item in recursos[tipo]:
            unicos[(tipo, str(item["id"]))] = {
                "tipo": tipo, "id_externo": str(item["id"]),
                "id_pai_externo": None if item.get("id_pai") is None else str(item["id_pai"]),
                "nome": item.get("nome"), "posicao": item.get("posicao"), "dados": item.get("dados") or {}}
    linhas = await conexao.fetch(
        """with entrada as (
             select * from jsonb_to_recordset($2::jsonb)
               as x(tipo text, id_externo text, id_pai_externo text, nome text, posicao int, dados jsonb)
           ), gravados as (
             insert into agentesia_helena_recursos
               (id_escritorio, tipo, id_externo, id_pai_externo, nome, posicao, dados, visto_em, sumiu_em)
             select $1::uuid, tipo, id_externo, id_pai_externo, nome, posicao, coalesce(dados, '{}'::jsonb), $3, null
             from entrada
             on conflict (id_escritorio, tipo, id_externo) do update set
               id_pai_externo = excluded.id_pai_externo, nome = excluded.nome, posicao = excluded.posicao,
               dados = excluded.dados, visto_em = excluded.visto_em, sumiu_em = null
             returning tipo, (xmax = 0) as novo
           ), sumidos as (
             update agentesia_helena_recursos r set sumiu_em = $3
             where r.id_escritorio = $1::uuid and r.tipo = any($4::text[]) and r.sumiu_em is null
               and not exists (select 1 from entrada e where e.tipo = r.tipo and e.id_externo = r.id_externo)
             returning r.tipo
           ), escritorio as (
             update agentesia_escritorios set sincronizado_em = $3 where id = $1::uuid returning 1
           )
           select t.tipo,
                  (select count(*) from gravados g where g.tipo = t.tipo)::int as total,
                  (select count(*) from gravados g where g.tipo = t.tipo and g.novo)::int as novos,
                  (select count(*) from sumidos s where s.tipo = t.tipo)::int as sumiram,
                  (select count(*) from escritorio)::int as _e
           from unnest($4::text[]) as t(tipo)""",
        id_escritorio, json.dumps(list(unicos.values()), ensure_ascii=False, default=str), agora, tipos)
    por_tipo = {l["tipo"]: {"total": l["total"], "novos": l["novos"], "sumiram": l["sumiram"]} for l in linhas}
    return {t: por_tipo[t] for t in tipos}


_NAO_LIDA = object()


async def sincronizar(*, repo: Any, id_escritorio: str, helena: HelenaConta,
                      parceiro: HelenaConta | None = None, id_conta: str | None = None,
                      com_usuarios: bool = True, id_usuario: str | None = None,
                      ja_lidos: dict[str, Any] | None = None, canais_gravados: bool = False,
                      empresa: Any = _NAO_LIDA, escritorio: dict[str, Any] | None = None) -> dict[str, Any]:
    """Lê a conta e atualiza a cópia. Devolve, por tipo, quantos existem, quantos são novos e quantos sumiram.
    Com o token de parceiro, também guarda os dados cadastrais da empresa (sem e-mail/telefone).
    Com `com_usuarios`, alinha também os logins do painel (agentesia_usuarios) com os usuários da conta, usando a
    mesma lista lida (resultado em "usuarios"; se a lista não veio, o erro já está em erros["usuario"]).
    O onboarding passa o que já leu (`ja_lidos`, `empresa`: dict, None ou ErroHelenaApi) e `canais_gravados` quando
    o passo "canais" acabou de gravar os números; a leitura do que falta e a da empresa vão em paralelo."""
    pool = repo.pool
    ler_empresa = empresa is _NAO_LIDA and parceiro is not None and bool(id_conta)
    if ler_empresa:
        juntos = await em_paralelo({"conta": ler_conta(helena, ja_lidos), "empresa": dados_da_empresa(parceiro, id_conta)})
        if isinstance(juntos["conta"], BaseException):
            raise juntos["conta"]
        recursos, erros = juntos["conta"]
        empresa = juntos["empresa"]
    else:
        recursos, erros = await ler_conta(helena, ja_lidos)
    conta = None
    if isinstance(empresa, ErroHelenaApi):
        erros["empresa"] = empresa.motivo
    elif isinstance(empresa, BaseException):
        raise empresa
    elif isinstance(empresa, dict):
        conta = empresa
    ids: dict[str, Any] = {}
    if "etiqueta" in recursos:
        ids["etiquetas"] = ids_das_etiquetas_padrao(recursos["etiqueta"])
    if "equipe" in recursos:
        equipe_ia = next((e for e in recursos["equipe"] if _chave_nome(e.get("nome")) == _chave_nome(EQUIPE_IA)), None)
        if equipe_ia:
            ids["id_departamento"] = equipe_ia["id"]
    if conta is not None or ids:
        await salvar_dados_helena(pool, id_escritorio, conta=conta, ids=ids)
    if "canal" in recursos and not canais_gravados:
        canais = [r["_canal"] for r in recursos["canal"]]
        # Mesmo caminho do botão "Atualizar números": upsert por id do canal e desliga os que sumiram.
        await repo.sincronizar_canais(id_escritorio, [
            {**c, "numero_normalizado": normalizar_telefone(c["numero"]) or c["numero"]} for c in canais])
        await gravar_detalhes_canais(pool, id_escritorio, canais)

    agora = datetime.now(timezone.utc)
    # Uma ida ao banco para a cópia inteira (antes: uma por item, ~170 numa conta média = ~35 s a 200 ms cada).
    tipos = await gravar_copia(pool, id_escritorio, recursos, agora)
    alinhados: dict[str, Any] | None = None
    if com_usuarios and "usuario" in recursos:
        from app.gestao import usuarios_helena
        try:
            alinhados = await usuarios_helena.sincronizar(
                repo=repo, id_escritorio=id_escritorio, lista=[r["_usuario"] for r in recursos["usuario"]],
                id_usuario=id_usuario, escritorio=escritorio)
        except Exception as erro:                   # noqa: BLE001 — opcional: não derruba a cópia
            erros["usuarios_painel"] = usuarios_helena.erro_legivel(erro)
    return {"sincronizado_em": agora.isoformat() if recursos else None, "tipos": tipos, "erros": erros,
            "completa": not erros, "empresa": conta, "usuarios": alinhados}


async def listar(pool: Any, id_escritorio: str, *, tipo: str | None = None, incluir_sumidos: bool = False) -> list[dict[str, Any]]:
    linhas = await pool.fetch(
        """select id, tipo, id_externo, id_pai_externo, nome, posicao, dados, visto_em, sumiu_em
           from agentesia_helena_recursos
           where id_escritorio = $1::uuid and ($2::text is null or tipo = $2) and ($3 or sumiu_em is null)
           order by tipo, id_pai_externo nulls first, posicao nulls last, nome""",
        id_escritorio, tipo, incluir_sumidos)
    saida = []
    for linha in linhas:
        item = dict(linha)
        item["id"] = str(item["id"])
        if isinstance(item.get("dados"), str):
            item["dados"] = json.loads(item["dados"] or "{}")
        saida.append(item)
    return saida


# ---------------------------------------------------------------------------------------- sincronização diária (12/12)
def segundos_ate(hora: int, agora: datetime | None = None) -> float:
    """Segundos até a próxima `hora` cheia no horário de Brasília."""
    from datetime import timedelta
    from app.notificacoes import fuso
    agora = (agora or datetime.now(timezone.utc)).astimezone(fuso())
    alvo = agora.replace(hour=hora, minute=0, second=0, microsecond=0)
    if alvo <= agora:
        alvo += timedelta(days=1)
    return (alvo - agora).total_seconds()


async def sincronizar_com_lawchat_agora(pool: Any, *, token: str, url_base: str, conta_lawchat: str | None,
                                        origem: str = "diaria") -> dict[str, Any]:
    """O mesmo "Sincronizar com LawChat" da tela Contas, sem pessoa: puxa todas as empresas do parceiro, cria/atualiza,
    pula as canceladas novas e encerra a que virou cancelada. Fica registrado em agentesia_alteracoes."""
    from app.canal.helena_conta import HelenaParceiro
    parceiro = HelenaParceiro(token, url_base)
    try:
        empresas = await parceiro.todas_as_empresas_completas()
    finally:
        try:
            await parceiro._http.aclose()
        except Exception:                           # noqa: BLE001
            pass
    feito = await sincronizar_contas(pool, empresas, conta_lawchat=conta_lawchat)
    resumo = (f"Sincronização {origem} com LawChat: {feito['criadas']} criadas, {feito['atualizadas']} atualizadas, "
              f"{feito['canceladas']} canceladas ({len(feito['encerradas'])} encerradas agora), {feito['com_erro']} com erro")
    await pool.execute(
        """insert into agentesia_alteracoes (tabela, acao, resumo, depois)
           values ('agentesia_escritorios', 'sincronizou_contas', $1, $2::jsonb)""",
        resumo, json.dumps({k: feito[k] for k in ("total", "criadas", "atualizadas", "canceladas", "encerradas", "com_erro")},
                           ensure_ascii=False))
    return feito


async def atualizar_numeros(pool: Any, url_base: str) -> dict[str, int]:
    """Números novos das contas que têm agente, uma vez por dia (20/12: os números só eram lidos no botão Sincronizar, e
    um número criado depois ficava fora do painel, sem dar para pôr a IA nele). Só acrescenta e atualiza o nome: quem
    desliga número continua sendo a pessoa. Uma conta com erro não para as outras."""
    import asyncio
    import logging
    from app.banco.postgres import token_helena
    from app.gestao.repositorio import RepositorioGestao
    repo = RepositorioGestao(pool)
    feito = {"contas": 0, "novos": 0, "com_erro": 0}
    for linha in await pool.fetch(
            """select e.id, (select count(*)::int from agentesia_canais c where c.id_escritorio = e.id) as tinha
               from agentesia_escritorios e
               where exists (select 1 from agentesia_agentes a where a.id_escritorio = e.id and a.situacao <> 'arquivado')
               order by e.criado_em"""):
        id_escritorio = str(linha["id"])
        try:
            token = await token_helena(pool, id_escritorio)
            if not token:
                continue
            helena = HelenaConta(token, url_base)
            try:
                canais = await helena.canais()
            finally:
                await helena._http.aclose()
            atuais = await repo.sincronizar_canais(id_escritorio, [
                {**c, "numero_normalizado": normalizar_telefone(c["numero"]) or c["numero"]} for c in canais], desligar=False)
            await gravar_detalhes_canais(pool, id_escritorio, canais)
            feito["contas"] += 1
            feito["novos"] += max(0, len(atuais) - linha["tinha"])
        except Exception as erro:                   # noqa: BLE001
            feito["com_erro"] += 1
            logging.getLogger("agentesia.sync_contas").warning("números da conta %s: %s", id_escritorio, type(erro).__name__)
        await asyncio.sleep(1)
    return feito


class SincronizadorDiario:
    """12/12 (dono): "faça um cron 1 vez ao dia para puxar status": todo dia às AGENTESIA_SYNC_CONTAS_HORA (padrão 6h,
    Brasília) roda a sincronização com a LawChat. Sem AGENTESIA_HELENA_TOKEN_PARCEIRO no servidor, não faz nada."""

    def __init__(self, pool: Any, url_base: str, hora: int = 6) -> None:
        self.pool, self.url_base, self.hora = pool, url_base, hora

    async def rodar(self) -> None:
        import asyncio
        import logging
        import os
        log = logging.getLogger("agentesia.sync_contas")
        while True:
            await asyncio.sleep(segundos_ate(self.hora))
            try:
                log.info("números das contas: %s", await atualizar_numeros(self.pool, self.url_base))
            except Exception:                       # noqa: BLE001 — não impede a sincronização das empresas
                log.exception("atualização diária dos números falhou")
            token = os.environ.get("AGENTESIA_HELENA_TOKEN_PARCEIRO")
            if not token:
                log.warning("sincronização diária de contas: sem AGENTESIA_HELENA_TOKEN_PARCEIRO, pulada")
                continue
            try:
                feito = await sincronizar_com_lawchat_agora(
                    self.pool, token=token, url_base=self.url_base,
                    conta_lawchat=os.environ.get("AGENTESIA_HELENA_CONTA_LAWCHAT", "").strip().lower() or None)
                log.info("sincronização diária de contas: %s", {k: feito[k] for k in ("total", "criadas", "canceladas", "com_erro")})
            except Exception:                       # noqa: BLE001 — tenta de novo amanhã
                log.exception("sincronização diária de contas falhou")
