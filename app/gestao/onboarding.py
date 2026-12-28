"""Onboarding da conta (primeira criação do escritório), em passos com resultado guardado no escritório.

O Weaver fazia isto em três botões (Sincronizar, Criar Agente, Habilitar Funções) e deixava cliente sem painel e sem
etiqueta. Aqui cada passo volta com situacao ok | feito | aviso | erro | pulado (o mesmo `ativacao.Passo`) e o
resultado fica em agentesia_escritorios.onboarding (migração 006):

Ordem da primeira criação pedida pelo dono (um passo a passo só, retomável: cada passo reaproveita o que já existe):

  token          token da conta no cofre e aceito pela Helena. Sem token e com o token de parceiro, ao avançar cria
                 "IA LawChat" (POST core/v1/company/{id}/tokens), guarda no cofre e só o final no banco
  webhook        a assinatura de webhook existe e aponta para a URL do escritório (cria ou corrige ao avançar)
  equipe         a equipe "🤖 Comercial IA" existe (opcional: cria ao avançar só com criar_equipe_ia, isDefault=true)
  etiquetas      as 7 etiquetas padrão existem na conta (cria as que faltam ao avançar; ids em dados_helena)
  painel         (a) um painel existente está escolhido e as colunas estão ligadas aos 6 tipos (SDR, COMERCIAL,
                 CONTRATO, AGUARDANDO_ASSINATURA, CONTRATO_ASSINADO, DESQUALIFICADO), pelo nome ou pela tela;
                 se UM painel só tem as 6 etapas fixas (painel_crm_padrao), ele é escolhido ao avançar; com mais
                 de um ou nenhum, a tela escolhe (e liga as etapas)
  painel_padrao  (b) criar o painel "🤖 CRM COMERCIAL IA": a API pública não cria painel (o n8n usa a API interna
                 com login de usuário por código no e-mail). Fica pendente até o dono decidir; opcional
  canais         os números da conta foram lidos (sincroniza ao avançar) e há pelo menos um conectado
  sincronizacao  dados da empresa (CNPJ, razão social, endereço, plano, e-mail de contato) e cópia da conta
                 (agentesia_helena_recursos) feitas ao avançar
  usuarios       (opcional, não trava) os usuários da conta na LawChat viram logins do painel (agentesia_usuarios):
                 cria, atualiza nome/e-mail/papel e desativa quem saiu (usuarios_helena). Conferir só conta o que faria
  zapsign        token e modelo da ZapSign (opcional: só quem usa contrato)
  produto        há um produto (agente) ativado; só informativo (é da ativação do agente, não trava a conta)

`aplicar=False` só confere (nada muda na Helena). `aplicar=True` faz o que o passo pode fazer sozinho.
Avançar sem lista de passos não refaz o que já está pronto (a cópia já feita fica; números e ids só gravam o que
mudou); `forcar` refaz. As leituras da LawChat vão juntas e a cópia da conta é gravada numa ida ao banco.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import asyncpg
import httpx

from app.canal.helena import normalizar_telefone
from app.canal.helena_conta import EVENTOS_DO_ATENDIMENTO, NOME_DA_ASSINATURA, ErroHelenaApi, HelenaConta
from app.canal.webhook import url_do_escritorio
from app.gestao import ativacao, sincronizar_conta, usuarios_helena
from app.gestao.ativacao import Passo, Resultado

PASSOS: list[tuple[str, str]] = [
    ("token", "Token da conta na LawChat (IA LawChat)"),
    ("webhook", "Recebimento das mensagens (webhook)"),
    ("equipe", "Equipe da IA na LawChat (🤖 Comercial IA)"),
    ("etiquetas", "Etiquetas padrão"),
    ("painel", "Painel do CRM e etapas por tipo"),
    ("painel_padrao", "Criar o painel padrão (🤖 CRM COMERCIAL IA)"),
    ("canais", "Números de WhatsApp"),
    ("sincronizacao", "Dados da empresa e cópia da conta"),
    ("usuarios", "Usuários da conta (entram pelo login da LawChat)"),
    ("login_integrado", "Central de Atendimento dentro do painel (login integrado)"),
    ("zapsign", "Contrato na ZapSign (opcional)"),
    ("produto", "Primeiro produto"),
]
CODIGOS = [c for c, _ in PASSOS]
# Só o que é DA CONTA trava o onboarding. Equipe da IA é opcional (vira a equipe padrão da conta: só quando pedido);
# números e primeiro produto são da ativação do agente e aparecem só como informação.
OBRIGATORIOS = {"token", "webhook", "etiquetas", "painel"}
# Passos que o "Avançar" sem lista aplica. A equipe fica de fora: criar "🤖 Comercial IA" com isDefault=true muda a
# equipe padrão da conta do cliente (todas as conversas novas caem nela). Só com criar_equipe_ia ou passos=["equipe"].
APLICADOS_POR_PADRAO = [c for c in CODIGOS if c != "equipe"]


def _titulo_chave(titulo: Any) -> str:
    """Título de etapa sem emoji, acento, espaço e caixa: "📞SDR" == "sdr", "✍️ Aguardando Assinatura" == "aguardandoassinatura"."""
    import unicodedata
    texto = unicodedata.normalize("NFKD", str(titulo or ""))
    return "".join(c for c in texto if c.isalnum() and c.isascii()).lower()


def _sem_analise(mapa: dict[str, str]) -> str:
    """Cobrança da etapa "Análise Manual" (dono, 27/12): sem ela o lead em análise só ganha a etiqueta."""
    return "" if mapa.get(sincronizar_conta.ANALISE_MANUAL) else \
        "; falta a etapa \"Análise Manual\": crie no painel, entre Comercial e Contrato, e avance de novo"


def _ligados(mapa: dict[str, str]) -> str:
    return f"{sum(t in mapa for t in sincronizar_conta.TIPOS_DE_ETAPA)}/6 tipos ligados"


def etapas_do_painel_padrao(painel: dict[str, Any]) -> dict[str, str] | None:
    """{tipo: id da coluna} quando o painel tem as 6 etapas fixas do painel padrão (painel_crm_padrao), pelo título;
    None quando falta alguma. Colunas a mais não atrapalham."""
    from app.gestao import painel_crm_padrao
    por_titulo: dict[str, str] = {}
    for etapa in painel.get("etapas") or []:
        chave = _titulo_chave(etapa.get("titulo"))
        if etapa.get("id") and chave and chave not in por_titulo:
            por_titulo[chave] = str(etapa["id"])
    mapa = {}
    for tipo, titulo in zip(painel_crm_padrao.TIPOS_NA_ORDEM, painel_crm_padrao.TITULOS_DAS_ETAPAS):
        achado = por_titulo.get(_titulo_chave(titulo))
        if not achado and tipo in painel_crm_padrao.OPCIONAIS:
            continue                                     # painel de antes de 27/12: ainda sem "Análise Manual"
        if not achado:
            return None
        mapa[tipo] = achado
    return mapa


NOME_DO_TOKEN = "IA LawChat"


IP_DO_SERVIDOR_PADRAO = "177.7.60.91"


async def _equipe_em_uso(pool: Any, id_escritorio: str, equipes: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Equipe da conta já ligada a um agente ativo do escritório (id_equipe_transferencia) e que ainda existe."""
    linhas = await pool.fetch(
        "select config ->> 'id_equipe_transferencia' as id from agentesia_agentes "
        "where id_escritorio = $1::uuid and situacao = 'ativo' and config ->> 'id_equipe_transferencia' is not null",
        id_escritorio)
    ligadas = {str(linha["id"]) for linha in linhas}
    return next((e for e in equipes if str(e.get("id")) in ligadas), None)


async def conferir_login_integrado(helena: HelenaConta, id_conta: str) -> tuple[str, str]:
    """(situação, detalhe) do login integrado da conta. Pede um link de entrada com o usuário da LawChat e descarta
    (o link é de uso único e nunca vai para log nem para a tela). Recusa por e-mail que não é usuário da conta também
    prova que o login integrado está liberado."""
    import os
    import re
    ip = os.environ.get("AGENTESIA_IP_SERVIDOR", IP_DO_SERVIDOR_PADRAO).strip() or IP_DO_SERVIDOR_PADRAO
    email = os.environ.get("AGENTESIA_HELENA_EMAIL_SUPORTE", "admin@lawchat.com.br").strip().lower() or "admin@lawchat.com.br"
    try:
        resposta = await helena.login_integrado(email=email, id_conta=id_conta, destino="/chat2/sessions")
        del resposta
        return "ok", "liberado: a Central abre dentro do painel"
    except ErroHelenaApi as erro:
        detalhe = str(erro.detalhe or "")
        if "EXTERNAL_LOGIN_SETUP" in detalhe:
            # 22/12: a plataforma recusa por dois motivos, e só um deles se resolve na tela da conta.
            if re.search(r"\bIPs?\b", detalhe):
                return "aviso", (f"falta o IP: na conta, em Ajustes › Integrações › Integração via API, abra a chave "
                                 f"\"{NOME_DO_TOKEN}\" e cadastre o IP {ip}. Até lá a Central abre só pelo login da plataforma.")
            return "aviso", ("falta liberar: peça à WTS para liberar o login integrado nesta conta. Até lá a Central abre só "
                             "pelo login da plataforma.")
        chave = re.search(r'"key"\s*:\s*"([A-Z_]+)"', detalhe)
        # ACCESS_DENIED (22/12, Renata e Sousa & Costa): o e-mail da LawChat não é usuário da conta, mas a Central abre.
        if chave and chave.group(1) in ("OTP_USER_NOT_FOUND", "ACCESS_DENIED"):
            return "ok", "liberado: a Central abre dentro do painel"
        qual = chave.group(1) if chave else (f"HTTP {erro.status}" if erro.status else erro.motivo)
        return "aviso", f"não deu para conferir agora ({qual}); confira de novo depois"
    except Exception as erro:  # noqa: BLE001 — opcional: vira texto e segue
        return "aviso", f"não deu para conferir agora ({type(erro).__name__}); confira de novo depois"


def _erro_helena(erro: ErroHelenaApi) -> str:
    return "a LawChat recusou o token" if erro.motivo == "token_recusado" else f"a LawChat não respondeu ({erro.motivo})"


async def conferir(
    *,
    repo: Any,
    id_escritorio: str,
    helena_de: Callable[[str], Awaitable[HelenaConta]],
    aplicar: bool,
    passos: list[str] | None = None,
    id_painel: str | None = None,
    titulo_painel: str | None = None,
    etapas_por_tipo: dict[str, str] | None = None,
    http: httpx.AsyncClient | None = None,
    parceiro: HelenaConta | None = None,
    id_conta: str | None = None,
    guardar_token: Callable[[str], Awaitable[Any]] | None = None,
    criar_equipe_ia: bool = False,
    id_usuario: str | None = None,
    forcar: bool = False,
    escritorio: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Confere (e, com aplicar, avança) os passos. `passos` limita o que é APLICADO; todos são conferidos.
    Sem `passos`, aplica APLICADOS_POR_PADRAO (+ equipe só com criar_equipe_ia).

    O Avançar não refaz o que já está pronto: a cópia da conta (sincronizacao) que já foi feita fica como está (o
    botão "Sincronizar conta" refaz), os números só são gravados quando mudaram desde a última gravação, e webhook,
    equipe, etiquetas, painel e ids só escrevem quando falta ou mudou algo (os já certos são só conferidos com a
    leitura que o passo já faz). `forcar` ou uma lista explícita de `passos` aplica de novo.
    As leituras da LawChat (números, assinaturas, equipes, etiquetas, painéis, usuários e empresa) vão juntas, e os
    ids do escritório (dados_helena) são gravados numa ida só no fim. `escritorio` (a linha já lida pela rota) evita
    reler o onboarding guardado, os dados_helena e a data da cópia."""
    alvo = set(passos or (APLICADOS_POR_PADRAO + (["equipe"] if criar_equipe_ia else [])))
    refazer = forcar or bool(passos)
    pool = repo.pool
    estado = _estado_do_escritorio(escritorio) if escritorio is not None else await _ler_estado(pool, id_escritorio)
    anterior, dados_helena = estado["onboarding"], estado["dados_helena"]
    antes = {p.get("codigo"): p for p in anterior.get("passos") or [] if isinstance(p, dict)}
    ids_antes = dict(dados_helena.get("ids") or {}) if isinstance(dados_helena.get("ids"), dict) else {}
    ids_novos: dict[str, Any] = {}                  # tudo o que vai para dados_helena.ids (uma escrita no fim)
    marcas: dict[str, str] = {}                     # impressão do que foi gravado, por passo (pular quando igual)
    feitos_em: dict[str, str] = {}                  # quando o passo foi aplicado de verdade pela última vez
    pulados: set[str] = set()
    if aplicar and not refazer and "sincronizacao" in alvo and _ja_aplicado(antes.get("sincronizacao")):
        pulados.add("sincronizacao")
    faz = lambda codigo: aplicar and codigo in alvo and codigo not in pulados  # noqa: E731
    r = Resultado()
    extra: dict[str, Any] = {}

    def passo(codigo: str) -> Passo:
        p = Passo(codigo, dict(PASSOS)[codigo])
        r.passos.append(p)
        return p

    integracoes: dict[str, Any] = {}
    helena: HelenaConta | None = None
    erro_token: BaseException | None = None
    inicio = await sincronizar_conta.em_paralelo({"integracoes": repo.integracoes(id_escritorio),
                                                  "helena": helena_de(id_escritorio)})
    if isinstance(inicio["integracoes"], BaseException):
        raise inicio["integracoes"]
    integracoes = inicio["integracoes"]
    if isinstance(inicio["helena"], BaseException):
        erro_token = inicio["helena"]
    else:
        helena = inicio["helena"]
    url = url_do_escritorio(id_escritorio)
    ler_assinaturas = bool(url) and not _endereco_local(url)
    vai_copiar = faz("sincronizacao")

    async def ler_tudo(h: HelenaConta) -> dict[str, Any]:
        chamadas: dict[str, Any] = {"canais": h.canais(), "equipes": h.equipes(), "etiquetas": h.etiquetas(),
                                    "paineis": h.paineis(), "usuarios": usuarios_helena.listar(h)}
        if ler_assinaturas:
            chamadas["assinaturas"] = h.assinaturas()
        if vai_copiar and parceiro is not None and id_conta:
            chamadas["empresa"] = sincronizar_conta.dados_da_empresa(parceiro, id_conta)
        return await sincronizar_conta.em_paralelo(chamadas)

    lidos: dict[str, Any] = {}

    def pegar(nome: str) -> Any:
        valor = lidos.get(nome)
        if isinstance(valor, BaseException):
            raise valor
        return valor

    # 1. Token
    p_token = passo("token")
    canais: list[dict[str, Any]] = []
    if helena is not None:
        lidos = await ler_tudo(helena)
    try:
        if erro_token is not None:
            raise erro_token
        canais = pegar("canais") or []
        p_token("ok", f"token aceito; {len(canais)} números na conta")
    except ErroHelenaApi as erro:
        helena = None
        p_token("erro", _erro_helena(erro))
    except Exception as erro:                       # sem token no cofre (HTTPException 409) etc.
        helena = None
        p_token("erro", getattr(erro, "detail", None) or str(erro) or "cadastre o token da LawChat")
    sem_token = helena is None and not ((integracoes.get("helena") or {}).get("tem_segredo"))
    token_criado = False
    if sem_token and faz("token") and parceiro is not None and id_conta and guardar_token is not None:
        # Só cria quando NÃO há token guardado (idempotente: um token recusado não gera outro sozinho).
        try:
            novo = await parceiro.criar_token(id_conta, NOME_DO_TOKEN)        # type: ignore[attr-defined]
            await guardar_token(novo)
            del novo
            helena = await helena_de(id_escritorio)
            lidos = await ler_tudo(helena)
            canais = pegar("canais") or []
            token_criado = True
            p_token("feito", f"token \"{NOME_DO_TOKEN}\" criado e guardado no cofre; {len(canais)} números na conta")
        except ErroHelenaApi as erro:
            helena = None
            p_token("erro", "não deu para criar o token da conta (" + erro.motivo + ")")
        except Exception as erro:
            helena = None
            p_token("erro", getattr(erro, "detail", None) or "não deu para guardar o token da conta")
    elif sem_token and parceiro is None:
        p_token("erro", "cadastre o token da LawChat (ou configure AGENTESIA_HELENA_TOKEN_PARCEIRO para criar)")
    if token_criado:
        integracoes = await repo.integracoes(id_escritorio)
    if helena is not None:
        final = (integracoes.get("helena") or {}).get("final_segredo")
        if final:
            ids_novos["token_final"] = final

    # 2. Webhook (a lista de assinaturas já veio na leitura junta; só chama de novo para criar ou corrigir)
    p_webhook = passo("webhook")
    config_helena = (integracoes.get("helena") or {}).get("config") or {}
    id_assinatura = config_helena.get("id_assinatura")
    if not url:
        p_webhook("pendente", "o servidor ainda não tem endereço público (AGENTESIA_URL_PUBLICA): o webhook é criado quando ele estiver no ar")
    elif _endereco_local(url):
        # A Helena não alcança localhost: não é erro da conta, só ainda não está no ar. Nem tenta (ela recusaria).
        p_webhook("pendente", "o sistema está rodando só neste computador; o webhook é criado sozinho quando ele estiver no ar (Easypanel)")
    elif helena is None:
        p_webhook("pulado", "depende do token")
    else:
        try:
            atuais = pegar("assinaturas") or []
            nossa = next((a for a in atuais if a["id"] == id_assinatura), None) or \
                next((a for a in atuais if a["nome"] == NOME_DA_ASSINATURA), None)
            certa = bool(nossa and nossa["url"] == url and nossa["ativa"]
                         and set(EVENTOS_DO_ATENDIMENTO) <= set(nossa["eventos"]))
            if faz("webhook"):
                assinatura = {**nossa, "acao": "ja_estava_certa"} if certa and nossa else \
                    await helena.garantir_assinatura(url, id_assinatura)
                if not (assinatura["acao"] == "ja_estava_certa" and id_assinatura == assinatura["id"]
                        and config_helena.get("webhook_conectado")):
                    await repo.salvar_integracao(id_escritorio, "helena", situacao="ok",
                                                 config={"id_assinatura": assinatura["id"], "webhook_conectado": True})
                ids_novos["id_assinatura"] = assinatura["id"]
                p_webhook("ok" if assinatura["acao"] == "ja_estava_certa" else "feito",
                          {"criada": "assinatura criada na LawChat", "corrigida": "assinatura corrigida na LawChat",
                           "ja_estava_certa": "assinatura já estava certa"}[assinatura["acao"]])
            else:
                p_webhook("ok" if certa else "pendente", "assinatura certa" if certa else "será criada ou corrigida ao avançar")
        except ErroHelenaApi as erro:
            p_webhook("erro", f"a LawChat não aceitou a assinatura ({erro.motivo})")
        except Exception as erro:
            p_webhook("erro", _inesperado(erro))

    # 3. Equipe da IA (como o n8n: "🤖 Comercial IA", isDefault=true)
    p_equipe = passo("equipe")
    equipes: Any = lidos.get("equipes")
    if helena is None:
        p_equipe("pulado", "depende do token")
    else:
        try:
            equipes = list(pegar("equipes") or [])
            achada = next((e for e in equipes if sincronizar_conta._chave_nome(e.get("nome"))
                           == sincronizar_conta._chave_nome(sincronizar_conta.EQUIPE_IA)), None)
            if achada:
                ids_novos["id_departamento"] = achada["id"]
                p_equipe("ok", f"{sincronizar_conta.EQUIPE_IA} existe")
            elif faz("equipe"):
                criada = await sincronizar_conta.criar_equipe_ia(helena, equipes)
                if criada.get("id"):
                    ids_novos["id_departamento"] = criada["id"]
                    equipes.append({"id": criada["id"], "nome": criada.get("nome"), "padrao": True})
                p_equipe("feito", f"{sincronizar_conta.EQUIPE_IA} criada (equipe padrão da conta)")
            elif em_uso := await _equipe_em_uso(pool, id_escritorio, equipes):
                # 22/12 (dono, Sousa & Costa): o escritório já ligou a IA a uma equipe dele; não falta criar outra.
                p_equipe("ok", f"a IA já usa a equipe {em_uso['nome']}")
            else:
                p_equipe("pendente", f"opcional: {sincronizar_conta.EQUIPE_IA} não existe; marque \"criar a equipe da IA\" "
                                     "para criar ao avançar (vira a equipe padrão da conta)")
        except ErroHelenaApi as erro:
            p_equipe("erro", f"não deu para ler ou criar a equipe ({erro.motivo})")
        except Exception as erro:
            p_equipe("erro", _inesperado(erro))

    # 4. Etiquetas padrão
    p_etiquetas = passo("etiquetas")
    etiquetas: Any = lidos.get("etiquetas")
    if helena is None:
        p_etiquetas("pulado", "depende do token")
    else:
        try:
            existentes = list(pegar("etiquetas") or [])
            faltam = sincronizar_conta.etiquetas_padrao_faltando(existentes)
            if faltam and faz("etiquetas"):
                criadas = await sincronizar_conta.garantir_etiquetas_padrao(helena, existentes)
                existentes = existentes + criadas["criadas"]
                if criadas["criadas"]:
                    p_etiquetas("feito", "criadas: " + ", ".join(c["nome"] for c in criadas["criadas"]))
                else:
                    p_etiquetas("ok", "as etiquetas padrão já existem na conta")
            elif faltam:
                p_etiquetas("pendente", "faltam: " + ", ".join(faltam))
            else:
                p_etiquetas("ok", f"as {len(sincronizar_conta.ETIQUETAS_PADRAO)} etiquetas padrão existem")
            etiquetas = existentes
            ids_etiquetas = sincronizar_conta.ids_das_etiquetas_padrao(existentes)
            if ids_etiquetas:
                ids_novos["etiquetas"] = ids_etiquetas
        except ErroHelenaApi as erro:
            p_etiquetas("erro", f"não deu para ler ou criar as etiquetas ({erro.motivo})")
        except Exception as erro:
            p_etiquetas("erro", _inesperado(erro))

    # 5. Painel do CRM. As etapas são fixas (painel_crm_padrao): o painel que tem as 6 é escolhido sozinho ao avançar
    # quando é o único assim; com mais de um, ou nenhum, a tela escolhe (e liga as etapas) ou cria o painel padrão.
    p_painel = passo("painel")
    crm = (integracoes.get("crm") or {}).get("config") or {}
    from app.gestao import painel_crm
    extra["painel_crm"] = {"criar_ligado": painel_crm.ligado(), "falta_configurar": painel_crm.faltando()}
    if helena is None:
        p_painel("pulado", "depende do token")
    else:
        try:
            paineis = [p for p in pegar("paineis") or [] if p.get("id")]
            padrao = {str(p["id"]): etapas_do_painel_padrao(p) for p in paineis}
            candidatos = [p for p in paineis if padrao[str(p["id"])]]
            extra["paineis"] = [{
                "id": p["id"], "titulo": p.get("titulo") or "(sem nome)", "colunas": len(p.get("etapas") or []),
                "padrao": bool(padrao[str(p["id"])]),
                "etapas": [{"id": e["id"], "titulo": e.get("titulo") or ""} for e in p.get("etapas") or [] if e.get("id")],
                "sugestao": padrao[str(p["id"])] or sincronizar_conta.mapear_etapas(p),
            } for p in paineis]
            if len(candidatos) == 1:
                extra["painel_sugerido"] = candidatos[0]["id"]
            escolhido = id_painel if faz("painel") and id_painel else None
            automatico = False
            if escolhido is None and faz("painel") and not crm.get("id_painel") and len(candidatos) == 1:
                escolhido, automatico = candidatos[0]["id"], True
            if escolhido is None and faz("painel") and etapas_por_tipo and crm.get("id_painel"):
                escolhido = crm["id_painel"]        # só remapear as etapas do painel já escolhido
            if escolhido:
                painel = next((p for p in paineis if str(p["id"]) == str(escolhido)), None)
                if not painel:
                    p_painel("erro", "o painel escolhido não existe nesta conta da LawChat")
                else:
                    fixas = padrao[str(painel["id"])]
                    mapa = sincronizar_conta.mapear_etapas(painel, {**(fixas or {}), **(etapas_por_tipo or {})})
                    titulo = titulo_painel or painel.get("titulo") or ""
                    igual = (not refazer and str(crm.get("id_painel") or "") == str(painel["id"])
                             and (crm.get("etapas_por_tipo") or {}) == mapa and crm.get("titulo_painel") == titulo
                             and ids_antes.get("id_painel") == str(painel["id"]) and ids_antes.get("etapas_por_tipo") == mapa)
                    if not igual:                   # o mesmo painel com as mesmas etapas: nada a gravar
                        await repo.salvar_integracao(id_escritorio, "crm", situacao="ok", config={
                            "id_painel": str(painel["id"]), "titulo_painel": titulo, "etapas_por_tipo": mapa})
                    ids_novos.update({"id_painel": str(painel["id"]), "etapas_por_tipo": mapa})
                    extra["etapas_por_tipo"] = mapa
                    faltam = [t for t in sincronizar_conta.TIPOS_DE_ETAPA if t not in mapa]
                    p_painel("aviso" if faltam or _sem_analise(mapa) else ("ok" if igual else "feito"),
                             f"painel {painel.get('titulo') or ''} "
                             + ("já estava escolhido" if igual else "escolhido")
                             + (" sozinho (tem as etapas padrão)" if automatico else "")
                             + f"; {_ligados(mapa)}"
                             + (f"; sem coluna para: {', '.join(faltam)}" if faltam else "") + _sem_analise(mapa))
            elif crm.get("id_painel"):
                painel = next((p for p in paineis if str(p["id"]) == str(crm["id_painel"])), None)
                if painel:
                    colunas = {e.get("id") for e in painel.get("etapas") or []}
                    mapa = {t: c for t, c in (crm.get("etapas_por_tipo") or {}).items() if c in colunas}
                    extra["etapas_por_tipo"] = mapa
                    faltam = [t for t in sincronizar_conta.TIPOS_DE_ETAPA if t not in mapa]
                    p_painel("aviso" if faltam or _sem_analise(mapa) else "ok",
                             f"painel {painel.get('titulo') or ''}; {_ligados(mapa)}"
                             + (f"; sem coluna para: {', '.join(faltam)}" if faltam else "") + _sem_analise(mapa))
                else:
                    p_painel("erro", f"o painel {crm.get('titulo_painel') or ''} não existe mais na LawChat; escolha outro")
            elif len(candidatos) == 1:
                p_painel("pendente", f"o painel {candidatos[0].get('titulo') or ''} tem as etapas padrão: é escolhido ao avançar")
            elif len(candidatos) > 1:
                p_painel("pendente", f"{len(candidatos)} painéis têm as etapas padrão: escolha qual a IA usa")
            elif not paineis:
                p_painel("erro", "a conta não tem painel de CRM: crie o painel padrão aqui ou um na LawChat "
                                 "(a API pública não cria painel)")
            else:
                p_painel("pendente", f"nenhum dos {len(paineis)} painéis tem as etapas padrão: escolha um e ligue as "
                                     "etapas, ou crie o painel padrão")
        except ErroHelenaApi as erro:
            p_painel("erro", f"não deu para ler os painéis ({erro.motivo})")
        except Exception as erro:
            p_painel("erro", _inesperado(erro))

    # 5b. Painel padrão: criado pela tela com código digitado (rotas_painel_crm, com travas). Nada é chamado aqui.
    p_padrao = passo("painel_padrao")
    if p_painel.situacao in ("ok", "feito", "aviso"):
        p_padrao("pulado", "usando um painel que já existe na conta")
    elif painel_crm.ligado() and not painel_crm.faltando():
        p_padrao("pendente", "opcional: \"Criar painel padrão\" (código por e-mail, simulação antes) ou escolha um "
                             "painel que já existe")
    else:
        falta = (["AGENTESIA_PAINEL_CRM_LIGADO=1"] if not painel_crm.ligado() else []) + painel_crm.faltando()
        p_padrao("pulado", "criar o painel padrão está desligado no servidor (falta " + ", ".join(falta)
                           + "): escolha um painel que já existe")

    # 6. Canais (números). Gravados só quando mudaram desde a última gravação (impressão em "marca").
    p_canais = passo("canais")
    canais_gravados = gravou = False
    if helena is None:
        p_canais("pulado", "depende do token")
    else:
        falhou_canais = None
        marca = _marca(canais)
        mesma = (antes.get("canais") or {}).get("marca") == marca
        if faz("canais") and (refazer or not mesma):
            try:
                await repo.sincronizar_canais(id_escritorio, [
                    {**c, "numero_normalizado": normalizar_telefone(c["numero"]) or c["numero"]} for c in canais if c["id"]])
                await sincronizar_conta.gravar_detalhes_canais(pool, id_escritorio, canais)
                marcas["canais"] = marca
                canais_gravados = gravou = True
            except asyncpg.UndefinedColumnError:
                marcas["canais"] = marca            # banco sem a 006: só não guarda nome e tipo
                canais_gravados = gravou = True
            except Exception as erro:
                falhou_canais = _inesperado(erro)
        elif mesma:
            marcas["canais"] = marca                # já gravados assim: nada a fazer
            canais_gravados = True
        conectados = [c for c in canais if c.get("ativo")]
        if falhou_canais:
            p_canais("aviso", "não deu para gravar os números: " + falhou_canais)
        elif not conectados:
            # Sem número não trava nada: o agente pode ser criado e configurado; o número entra depois.
            p_canais("pendente", "nenhum WhatsApp conectado ainda; dá para criar e configurar o agente. Depois de conectar o número, clique em Sincronizar conta")
        else:
            nomes = ", ".join((c.get("nome") or c.get("numero_formatado") or c.get("numero") or "?") for c in conectados[:3])
            p_canais("feito" if gravou else "ok",
                     f"{len(conectados)} conectado(s): {nomes}" + ("…" if len(conectados) > 3 else ""))

    # 7. ZapSign (opcional)
    p_zapsign = passo("zapsign")
    zapsign = integracoes.get("tramitasign" if ((integracoes.get("tramitasign") or {}).get("config") or {}).get("ativo") is True else "zapsign") or {}
    modelos = [m for m in (zapsign.get("config") or {}).get("modelos") or [] if m.get("id_modelo")]
    if zapsign.get("situacao") == "ok" and modelos:
        p_zapsign("ok", f"token testado e {len(modelos)} modelo(s)")
    elif zapsign.get("situacao") == "ok":
        p_zapsign("aviso", "token testado; falta escolher o modelo de contrato")
    elif zapsign.get("situacao") == "erro":
        p_zapsign("erro", "o token da ZapSign deu erro no teste")
    else:
        p_zapsign("pulado", "só para quem gera contrato pela IA (Integrações > ZapSign)")

    # 8. Primeiro produto: só informação (é da ativação do agente; não trava o onboarding da conta)
    p_produto = passo("produto")
    try:
        await _passo_produto(p_produto, repo, id_escritorio, helena, http, extra)
    except Exception as erro:
        p_produto("aviso", "não deu para conferir o produto agora: " + _inesperado(erro))

    # 6b. Dados da empresa e cópia da conta (com o que já foi lido acima; uma ida ao banco para a cópia inteira)
    p_sinc = passo("sincronizacao")
    if helena is None:
        p_sinc("pulado", "depende do token")
    elif faz("sincronizacao"):
        try:
            # Os usuários têm o passo próprio (abaixo): aqui só a cópia.
            ja_lidos = {"canal": lidos.get("canais"), "painel": lidos.get("paineis"),
                        "etiqueta": etiquetas if etiquetas is not None else lidos.get("etiquetas"),
                        "equipe": equipes if equipes is not None else lidos.get("equipes"),
                        "usuario": lidos.get("usuarios")}
            feita = await sincronizar_conta.sincronizar(
                repo=repo, id_escritorio=id_escritorio, helena=helena, parceiro=parceiro, id_conta=id_conta,
                com_usuarios=False, ja_lidos={t: v for t, v in ja_lidos.items() if v is not None},
                canais_gravados=canais_gravados,
                **({"empresa": lidos["empresa"]} if "empresa" in lidos else {}))
            extra["sincronizacao"] = feita
            if feita.get("empresa") is not None:
                dados_helena = {**dados_helena, "conta": feita["empresa"]}
            resumo = ", ".join(f"{v['total']} {t}" for t, v in feita["tipos"].items())
            if feita["erros"]:
                p_sinc("aviso", f"{resumo}; falhou: " + ", ".join(f"{t} ({m})" for t, m in feita["erros"].items()))
            else:
                p_sinc("feito", resumo)
        except asyncpg.UndefinedTableError:
            p_sinc("erro", "o banco ainda não tem a migração 006")
        except ErroHelenaApi as erro:
            p_sinc("aviso", f"não deu para copiar a conta ({erro.motivo})")
        except Exception as erro:
            p_sinc("aviso", "não deu para copiar a conta: " + _inesperado(erro))
    elif "sincronizacao" in pulados:
        quando = estado["sincronizado_em"]
        p_sinc("ok", (f"cópia de {quando:%d/%m/%Y %H:%M}" if quando else "cópia já feita")
               + "; para copiar de novo, use Sincronizar conta")
    else:
        quando = estado["sincronizado_em"]
        p_sinc("ok" if quando else "pendente",
               f"última em {quando:%d/%m/%Y %H:%M}" if quando else "ainda não sincronizada")

    # 6c. Usuários da conta → logins do painel (opcional: falha vira aviso, nunca trava). Só grava o que mudou.
    p_usuarios = passo("usuarios")
    if helena is None:
        p_usuarios("pulado", "depende do token")
    else:
        try:
            feito = await usuarios_helena.sincronizar(repo=repo, id_escritorio=id_escritorio, lista=pegar("usuarios"),
                                                      simular=not faz("usuarios"), id_usuario=id_usuario,
                                                      escritorio=escritorio)
            extra["usuarios"] = {k: v for k, v in feito.items() if k != "mudancas"}
            mudou = feito["criados"] + feito["atualizados"] + feito["desativados"]
            aviso = ("; " + feito["aviso"]) if feito.get("aviso") else ""
            if not faz("usuarios"):
                p_usuarios("pendente" if mudou else "ok",
                           (f"ao avançar: {feito['texto']}" if mudou else f"{feito['total']} usuário(s), tudo igual") + aviso)
            elif feito.get("aviso"):
                p_usuarios("aviso", feito["texto"] + aviso)
            else:
                p_usuarios("feito" if mudou else "ok", feito["texto"] if mudou else f"{feito['total']} usuário(s), tudo igual")
        except Exception as erro:                   # noqa: BLE001 — opcional: vira texto e segue
            p_usuarios("aviso", "não deu para ler os usuários: " + usuarios_helena.erro_legivel(erro))

    # 6d. Login integrado (dono, 16/12, Gasparotto): a Central só abre dentro do painel quando o IP do servidor está
    # cadastrado na chave da conta e a plataforma liberou o login integrado. A API não cadastra IP (só a tela da conta),
    # então aqui a conta é conferida e o passo diz o que falta. Opcional: nunca trava a ativação.
    p_login = passo("login_integrado")
    if helena is None or not id_conta:
        p_login("pulado", "depende do token")
    else:
        p_login(*await conferir_login_integrado(helena, str(id_conta)))
        if p_login.situacao == "ok":
            from app.gestao import rotas                  # liberou: a Central abre já, sem esperar os 10 min
            rotas._SEM_LOGIN_INTEGRADO.pop(str(id_escritorio), None)

    # ids do escritório: uma escrita só, e só do que mudou.
    mudaram = {k: v for k, v in ids_novos.items() if ids_antes.get(k) != v}
    if mudaram:
        await sincronizar_conta.salvar_dados_helena(pool, id_escritorio, ids=mudaram)
    dados_helena = {**dados_helena, "ids": {**ids_antes, **ids_novos}}

    ordem = {c: i for i, c in enumerate(CODIGOS)}
    r.passos.sort(key=lambda p: ordem[p.codigo])
    agora = datetime.now(timezone.utc).isoformat()
    for p in r.passos:
        anterior_p = antes.get(p.codigo) or {}
        if faz(p.codigo) and p.situacao in ("ok", "feito"):
            feitos_em[p.codigo] = agora
        elif anterior_p.get("feito_em") and p.situacao in ("ok", "feito"):
            feitos_em[p.codigo] = anterior_p["feito_em"]
    completo = all(p.situacao in ("ok", "feito") for p in r.passos if p.codigo in OBRIGATORIOS)
    onboarding = {
        "passos": [{"codigo": p.codigo, "titulo": p.titulo, "situacao": p.situacao, "detalhe": p.detalhe, "em": agora,
                    **({"feito_em": feitos_em[p.codigo]} if p.codigo in feitos_em else {}),
                    **({"marca": marcas[p.codigo]} if p.codigo in marcas else {})}
                   for p in r.passos],
        "concluido_em": (anterior.get("concluido_em") or agora) if completo else None,
        "atualizado_em": agora,
        "aplicado": aplicar,
    }
    await salvar(pool, id_escritorio, onboarding)
    return {**onboarding, "pronto": r.pronto, "completo": completo, "pendencias": r.pendencias,
            "obrigatorios": sorted(OBRIGATORIOS), "pulados": sorted(pulados),
            "dados_helena": dados_helena, **extra}


def _ja_aplicado(passo_guardado: dict[str, Any] | None) -> bool:
    """O passo foi aplicado de verdade (não só conferido) e ficou ok/feito."""
    p = passo_guardado or {}
    return p.get("situacao") in ("ok", "feito") and bool(p.get("feito_em"))


def _marca(canais: list[dict[str, Any]]) -> str:
    """Impressão dos números como a LawChat devolveu (id, número, ativo, nome, tipo): igual = nada a gravar."""
    import hashlib
    chave = sorted((str(c.get("id") or ""), str(c.get("numero") or ""), bool(c.get("ativo")), str(c.get("nome") or ""),
                    str(c.get("tipo_helena") or "")) for c in canais)
    return hashlib.sha1(json.dumps(chave, ensure_ascii=False).encode()).hexdigest()[:16]


def _onboarding_de(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor or "{}")
            if isinstance(valor, str):              # zerado como texto ('"{}"'): jsonb string dentro de string
                valor = json.loads(valor or "{}")
        except ValueError:
            valor = {}
    if not isinstance(valor, dict):
        return {"passos": []}
    if not isinstance(valor.get("passos"), list):
        valor = {**valor, "passos": []}
    return valor


def _dados_de(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor or "{}")
        except ValueError:
            valor = {}
    return valor if isinstance(valor, dict) else {}


def _data_de(valor: Any) -> datetime | None:
    if isinstance(valor, datetime):
        return valor
    if not valor:
        return None
    try:
        return datetime.fromisoformat(str(valor))
    except ValueError:
        return None


def _estado_do_escritorio(escritorio: dict[str, Any]) -> dict[str, Any]:
    """onboarding, dados_helena e sincronizado_em da linha já lida (select * de agentesia_escritorios)."""
    return {"onboarding": _onboarding_de(escritorio.get("onboarding")),
            "dados_helena": _dados_de(escritorio.get("dados_helena")),
            "sincronizado_em": _data_de(escritorio.get("sincronizado_em"))}


async def _ler_estado(pool: Any, id_escritorio: str) -> dict[str, Any]:
    """O mesmo de _estado_do_escritorio numa ida ao banco (funciona sem a 006: os campos vêm vazios)."""
    linha = await pool.fetchrow(
        """select to_jsonb(e) -> 'onboarding' as onboarding, to_jsonb(e) -> 'dados_helena' as dados_helena,
                  to_jsonb(e) ->> 'sincronizado_em' as sincronizado_em
           from agentesia_escritorios e where e.id = $1::uuid""", id_escritorio)
    return _estado_do_escritorio(dict(linha) if linha else {})


def _inesperado(erro: BaseException) -> str:
    """Falha que não era esperada, em texto legível e sem segredo (o tipo e um trecho mascarado)."""
    from app.gestao.painel_crm import mascarar
    texto = mascarar(str(getattr(erro, "detail", None) or erro))[:160]
    return f"falha inesperada ({type(erro).__name__}{': ' + texto if texto else ''})"


async def _passo_produto(p_produto: Passo, repo: Any, id_escritorio: str, helena: HelenaConta | None,
                         http: httpx.AsyncClient | None, extra: dict[str, Any]) -> None:
    agentes = await repo.agentes(id_escritorio)
    if not agentes:
        p_produto("pendente", "ative o primeiro produto (Produtos) para a IA ter um número e etapas")
    else:
        ligado = next((a for a in agentes if a.get("situacao") == "ativo"), None)
        if ligado:
            p_produto("ok", f"{ligado['nome']} ligado ({'teste' if ligado.get('modo') == 'teste' else 'para todos'})")
        else:
            agente = await repo.agente(id_escritorio, str(agentes[0]["id"]))
            if helena is None or agente is None:
                p_produto("aviso", f"{agentes[0]['nome']} criado e pausado; falta conferir a ativação")
            else:
                async def _mesma(_id: str) -> HelenaConta:
                    return helena                   # type: ignore[return-value]
                checagem = await ativacao.preparar(repo=repo, id_escritorio=id_escritorio, agente=agente,
                                                   modo=agente.get("modo") or "teste", aplicar=False,
                                                   helena_de=_mesma, http=http)
                extra["ativacao"] = checagem.como_dict()
                if checagem.pronto:
                    p_produto("aviso", f"{agente['nome']} pronto para ligar (Produtos > Ativar)")
                else:
                    p_produto("aviso", f"{agente['nome']}: " + "; ".join(checagem.pendencias))


async def guardar_painel(repo: Any, id_escritorio: str, painel: dict[str, Any], mapa: dict[str, str],
                         titulo: str | None = None, sem_uso: list[str] | None = None) -> dict[str, Any]:
    """Painel escolhido: na integração crm (que o motor lê: id_painel) e em dados_helena.ids (painel e etapas por tipo).
    sem_uso: etapas que o escritório não tem no CRM (a IA não move o card nesses momentos)."""
    config: dict[str, Any] = {"id_painel": painel["id"], "titulo_painel": titulo or painel["titulo"], "etapas_por_tipo": mapa}
    if sem_uso:
        config["etapas_sem_uso"] = list(sem_uso)
    await repo.salvar_integracao(id_escritorio, "crm", situacao="ok", config=config)
    await sincronizar_conta.salvar_dados_helena(repo.pool, id_escritorio,
                                                ids={"id_painel": painel["id"], "etapas_por_tipo": mapa})
    return config


async def ler(pool: Any, id_escritorio: str) -> dict[str, Any]:
    """Onboarding guardado (vazio se ainda não houve ou se o banco não tem a 006)."""
    valor = await pool.fetchval(
        "select to_jsonb(e) -> 'onboarding' from agentesia_escritorios e where e.id = $1::uuid", id_escritorio)
    if isinstance(valor, str):
        try:
            valor = json.loads(valor or "{}")
            if isinstance(valor, str):              # zerado como texto ('"{}"'): jsonb string dentro de string
                valor = json.loads(valor or "{}")
        except ValueError:
            valor = {}
    if not isinstance(valor, dict):
        return {}
    if not isinstance(valor.get("passos"), list):
        valor = {**valor, "passos": []}
    return valor


async def salvar(pool: Any, id_escritorio: str, onboarding: dict[str, Any]) -> bool:
    try:
        await pool.execute("update agentesia_escritorios set onboarding = $2::jsonb where id = $1::uuid",
                           id_escritorio, json.dumps(onboarding, ensure_ascii=False, default=str))
        return True
    except asyncpg.UndefinedColumnError:
        return False                                # banco sem a 006: o resultado só volta para a tela


def _endereco_local(url: str) -> bool:
    """URL que só existe neste computador (localhost, 127.x, 0.0.0.0, ::1, *.local): a Helena não consegue chamar."""
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "0.0.0.0", "::1") or host.startswith("127.") or host.endswith(".local") or host.endswith(".localhost")
