"""Primeiros passos do escritório: a lista que se marca sozinha no Início do cliente e a coluna "Progresso" das Contas.

Cada passo é lido do que já existe no banco (nada chama a Helena), na ordem do processo da LawChat (o dono pediu para
"forçar" esse caminho: número, CRM com as etapas certas, roteiro, dados da firma e só então ativar):

  conta       a equipe LawChat habilitou a função de agente da conta (Contas › Criar agente)
  whatsapp    há pelo menos um número de WhatsApp conectado na conta (botão: /minha-conta/canais)
  crm         painel do CRM escolhido e as 6 etapas da IA marcadas (config do CRM "etapas_por_tipo")
  roteiro     só no plano com mídia (Ouro para cima; conta sem plano também): um produto com os materiais
              principais gravados (ou deixados em texto), ou com a voz pronta escolhida. No plano sem mídia (ou sem
              produto com roteiro) o passo nem aparece.
  dados       Dados do escritório preenchidos (nome do escritório no mínimo): valem para todos os agentes
  produto     há um agente ligado (com um só produto de áudio com os áudios escolhidos e ainda não ativado, o botão
              leva a /ativar/<slug>, ou ?continuar=1 se for rascunho)
  followup    o follow-up está ligado nos agentes ligados

Saíram (pedido do dono): ZapSign (fica dentro da ativação do agente), conversa de teste e primeira recarga.
Situações: feito | pendente | nao_se_aplica (conta como feito). Cada passo leva `para`, a tela onde se resolve, e
`acao`, o texto do botão.
"""

from __future__ import annotations

import json
from typing import Any

import asyncpg

PASSOS: list[tuple[str, str]] = [
    ("conta", "Conta habilitada"),
    ("whatsapp", "WhatsApp conectado"),
    ("crm", "CRM criado com as etapas"),
    ("roteiro", "Roteiro gravado"),
    ("dados", "Dados do escritório"),
    ("produto", "Primeiro agente ativado"),
    ("followup", "Follow-up ligado"),
]
# O guia de cada passo, em português simples (vai para a tela e para os tutoriais em docs/tutoriais_primeiros_passos.md):
#   porque   para que serve, em uma frase
#   como     o passo a passo com os nomes reais dos botões
#   ganho    o que o escritório ganha ao concluir
#   minutos  tempo médio
#   depois_de  passos que precisam estar prontos antes (a tela mostra "Antes, conclua o passo N")
GUIA: dict[str, dict[str, Any]] = {
    "conta": {
        "porque": "É a liberação da equipe LawChat que permite ter agentes de IA na sua conta.",
        "como": ["A equipe LawChat libera a sua conta assim que o contrato é assinado.",
                 "Você não precisa fazer nada: este passo se marca sozinho."],
        "ganho": "A sua conta passa a poder ter agentes de IA.",
        "minutos": 0, "depois_de": [],
    },
    "whatsapp": {
        "porque": "O agente conversa com os leads pelo número de WhatsApp do escritório.",
        "como": ["Clique em “Conectar o número”: abre Ajustes › Conta › Canais de atendimento.",
                 "Adicione o canal de WhatsApp e leia o QR code com o celular do escritório "
                 "(no WhatsApp: Aparelhos conectados › Conectar um aparelho).",
                 "Quando o número aparecer como conectado, volte ao Painel inicial: o passo se marca sozinho."],
        "ganho": "As mensagens que chegam no seu WhatsApp passam a poder ser respondidas pela IA.",
        "minutos": 2, "depois_de": [],
    },
    "crm": {
        "porque": "O CRM é o quadro onde cada lead vira um cartão. A IA move o cartão sozinha de coluna em coluna, "
                  "do primeiro contato ao contrato assinado.",
        "como": ["Clique em “Criar o CRM” e veja as 7 colunas sugeridas.",
                 "Clique em “Abrir o CRM”, crie um painel novo e adicione as 7 colunas, nesta ordem.",
                 "Volte ao Painel inicial, abra o passo de novo e clique em “Já criei o CRM”.",
                 "Confira qual coluna é cada momento do atendimento (já vem sugerido pelo nome) e clique em “Salvar etapas”."],
        "ganho": "Você vê em que fase está cada lead, sem anotar nada: a IA organiza o quadro sozinha.",
        "minutos": 5, "depois_de": [],
    },
    "roteiro": {
        "porque": "Áudios em cada parte da conversa deixam o atendimento mais humano e passam confiança ao lead.",
        "como": ["Clique em “Escolher os áudios” e escolha o produto.",
                 "Escolha um caminho: voz pronta (áudios já gravados, é só ouvir e escolher a voz) "
                 "ou voz própria (a sua equipe grava cada parte do roteiro).",
                 "É um ou outro: todos os áudios com a voz pronta, ou todos com a voz da equipe."],
        "ganho": "O agente já sai com o áudio certo em cada momento da conversa.",
        "minutos": 5, "depois_de": [],
    },
    "dados": {
        "porque": "Nome, endereço, CNPJ, site e redes do escritório entram em todos os agentes. "
                  "O lead confia mais quando o agente sabe responder isso.",
        "como": ["Clique em “Preencher dados”.",
                 "Preencha pelo menos o nome do escritório; o resto ajuda o agente a tirar dúvidas.",
                 "Clique em “Salvar dados”."],
        "ganho": "Você preenche uma vez só e todo agente novo já nasce com os dados do escritório.",
        "minutos": 2, "depois_de": [],
    },
    "produto": {
        "porque": "O agente é quem responde os leads por você, a qualquer hora: faz a triagem, explica o serviço "
                  "e leva o lead até o contrato.",
        "como": ["Clique em “Abrir a Biblioteca” e escolha o produto (por exemplo, BPC/LOAS ou Auxílio-Acidente).",
                 "Clique em “Ativar” e siga os passos da ativação, um por vez.",
                 "No último passo, ligue o agente: ele começa a responder as próximas mensagens."],
        "ganho": "A IA começa a atender os leads no seu WhatsApp, 24 horas por dia.",
        "minutos": 10, "depois_de": ["whatsapp", "crm", "roteiro", "dados"],
    },
    "followup": {
        "porque": "Muitos leads param de responder no meio da conversa. O follow-up manda uma nova mensagem "
                  "na hora certa para retomar.",
        "como": ["Clique em “Ligar follow-up”: abre o follow-up do agente.",
                 "Ligue o follow-up. As mensagens de retorno já vêm prontas; confira e ajuste se quiser.",
                 "Salve. A partir daí o agente chama de novo quem parou de responder."],
        "ganho": "Você recupera leads que iam se perder, sem ninguém da equipe precisar lembrar.",
        "minutos": 2, "depois_de": ["produto"],
    },
}
FEITOS = ("feito", "nao_se_aplica")
INTEGRACOES = "/integracoes"
CANAIS = "/minha-conta/canais"
# As 6 colunas que o CRM da IA exige (sincronizar_conta.TIPOS_DE_ETAPA; "Análise Manual" é opcional).
TIPOS_CRM = ("SDR", "COMERCIAL", "CONTRATO", "AGUARDANDO_ASSINATURA", "CONTRATO_ASSINADO", "DESQUALIFICADO")


def _obj(valor: Any) -> dict[str, Any]:
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except json.JSONDecodeError:
            return {}
    return valor if isinstance(valor, dict) else {}


def _followup_ligado(config: dict[str, Any]) -> bool:
    try:
        from app.followup import padrao
        return bool(padrao.situacao(config)["ligado"])
    except Exception:                                   # sem o módulo (ou config estranha): lê o campo direto
        return bool(_obj(config.get("followup")).get("ativo"))


_EXISTE_GRAVACAO = """exists (select 1 from agentesia_roteiro_gravacoes g where g.id_escritorio = $1::uuid
                             and g.chave = case when nullif(r.chave_geral, '') is not null then 'geral:' || r.chave_geral
                                                else 'parte:' || r.id::text end)"""
# Com a 021, no modo 'gravar' só a gravação PRÓPRIA conta (a da voz pronta não vai: não se mistura voz, 29/11).
_EXISTE_GRAVACAO_021 = _EXISTE_GRAVACAO[:-1] + " and (v.modo is distinct from 'gravar' or g.origem = 'propria'))"
# Com a 021: parte deixada em texto conta como resolvida, e escolher a voz pronta do produto conclui o passo.
# 12/12 (migração da Karina, voz própria com as partes sem gravação em texto, decisão do dono): a parte marcada como
# texto (partes_em_texto) conta nos dois modos; antes só no 'pronta' e o passo nunca fechava.
_SQL_ROTEIRO_021 = f"""select b.nome,
                      count(*) filter (where r.secao <> 'objecoes') as obrigatorias,
                      count(*) filter (where r.secao <> 'objecoes' and ({_EXISTE_GRAVACAO_021}
                                       or r.id = any(coalesce(v.partes_em_texto, '{{}}'::uuid[])))) as gravadas,
                      coalesce(bool_or(v.modo = 'pronta'), false) as voz_pronta
                 from agentesia_biblioteca_produtos b
                 join agentesia_roteiro_partes r on r.id_produto_biblioteca = b.id and r.ativo
                 left join agentesia_voz_do_produto v on v.id_escritorio = $1::uuid and v.id_produto_biblioteca = b.id
                where b.modo_midia = 'audio' and b.status = 'publicado'
                group by b.id, b.nome order by b.nome"""
_SQL_ROTEIRO = f"""select b.nome,
                      count(*) filter (where r.secao <> 'objecoes') as obrigatorias,
                      count(*) filter (where r.secao <> 'objecoes' and {_EXISTE_GRAVACAO}) as gravadas,
                      false as voz_pronta
                 from agentesia_biblioteca_produtos b
                 join agentesia_roteiro_partes r on r.id_produto_biblioteca = b.id and r.ativo
                where b.modo_midia = 'audio' and b.status = 'publicado'
                group by b.id, b.nome order by b.nome"""
# Produtos de áudio em que o escritório já escolheu os áudios (021) e que ainda não foram ativados (só rascunho, ou nada).
_SQL_PARA_ATIVAR = """select b.slug, b.nome,
                             exists (select 1 from agentesia_produtos_ativados a where a.id_escritorio = $1::uuid
                                        and a.id_produto_biblioteca = b.id and a.excluido_em is null
                                        and a.status = 'rascunho') as rascunho
                        from agentesia_voz_do_produto v
                        join agentesia_biblioteca_produtos b on b.id = v.id_produto_biblioteca
                       where v.id_escritorio = $1::uuid and b.modo_midia = 'audio' and b.status = 'publicado'
                         and exists (select 1 from agentesia_roteiro_partes r where r.id_produto_biblioteca = b.id and r.ativo)
                         and not exists (select 1 from agentesia_produtos_ativados a where a.id_escritorio = $1::uuid
                                            and a.id_produto_biblioteca = b.id and a.excluido_em is null
                                            and a.status <> 'rascunho')
                       order by b.nome"""


async def _roteiro(pool: Any, id_escritorio: str) -> dict[str, Any] | None:
    """None = o passo não aparece (plano sem mídia, ou nenhum produto com roteiro). Senão {"concluido": nome do 1º
    produto com os materiais principais resolvidos (gravados, com voz pronta ou deixados em texto), ou None; "ativar":
    {slug, nome, rascunho} quando há UM só produto de áudio com a escolha dos áudios feita e ainda não ativado}.
    Mesma regra da tela do roteiro (rotas_roteiro_gravacao): obrigatórias = partes ativas fora de "objecoes"; parte em
    texto conta como resolvida; conta sem plano é liberada."""
    try:
        plano = await pool.fetchrow(
            """select p.midia from agentesia_carteiras c join agentesia_planos p on p.id = c.id_plano
                where c.id_escritorio = $1::uuid""", id_escritorio)
        if plano is not None and not plano["midia"]:
            return None
        try:
            linhas = await pool.fetch(_SQL_ROTEIRO_021, id_escritorio)
            para_ativar = await pool.fetch(_SQL_PARA_ATIVAR, id_escritorio)
        except asyncpg.UndefinedTableError:                # sem a 021 (ou sem a 019: a consulta de baixo também cai)
            linhas = await pool.fetch(_SQL_ROTEIRO, id_escritorio)
            para_ativar = []
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError):
        return None
    if not linhas:
        return None
    ativar = ({"slug": para_ativar[0]["slug"], "nome": para_ativar[0]["nome"], "rascunho": bool(para_ativar[0]["rascunho"])}
              if len(para_ativar) == 1 else None)
    pronto = next((l["nome"] for l in linhas
                   if l["voz_pronta"] or (l["obrigatorias"] and l["gravadas"] >= l["obrigatorias"])), None)
    if pronto is None:
        # Quem escolheu uma voz pronta (migração 020) também cumpriu o passo, mesmo deixando os honorários em texto.
        try:
            pronto = await pool.fetchval(
                """select b.nome from agentesia_roteiro_gravacoes g
                     join agentesia_roteiro_partes r on r.ativo and g.chave = case
                          when nullif(r.chave_geral, '') is not null then 'geral:' || r.chave_geral else 'parte:' || r.id::text end
                     join agentesia_biblioteca_produtos b on b.id = r.id_produto_biblioteca
                    where g.id_escritorio = $1::uuid and g.origem = 'pronta' and b.modo_midia = 'audio' and b.status = 'publicado'
                      and not exists (select 1 from agentesia_voz_do_produto v where v.id_escritorio = g.id_escritorio
                                         and v.id_produto_biblioteca = b.id and v.modo = 'gravar')
                    order by b.nome limit 1""", id_escritorio)
        except asyncpg.UndefinedTableError:          # sem a 021: sem escolha "gravar"
            pronto = await _reserva_sem_021(pool, id_escritorio)
        except asyncpg.UndefinedColumnError:
            pronto = None
    return {"concluido": pronto, "ativar": ativar}


async def _reserva_sem_021(pool: Any, id_escritorio: str) -> str | None:
    try:
        return await pool.fetchval(
                    """select b.nome from agentesia_roteiro_gravacoes g
                         join agentesia_roteiro_partes r on r.ativo and g.chave = case
                              when nullif(r.chave_geral, '') is not null then 'geral:' || r.chave_geral else 'parte:' || r.id::text end
                         join agentesia_biblioteca_produtos b on b.id = r.id_produto_biblioteca
                        where g.id_escritorio = $1::uuid and g.origem = 'pronta' and b.modo_midia = 'audio' and b.status = 'publicado'
                        order by b.nome limit 1""", id_escritorio)
    except (asyncpg.UndefinedTableError, asyncpg.UndefinedColumnError):
        return None


_SQL_PASSOS = """
select exists(select 1 from agentesia_escritorios where id = $1::uuid) as existe,
       (select e.config from agentesia_escritorios e where e.id = $1::uuid) as config,
       (select i.situacao from agentesia_integracoes i where i.id_escritorio = $1::uuid and i.tipo = 'helena') as helena,
       (select coalesce(json_agg(json_build_object('tipo', i.tipo, 'situacao', i.situacao, 'config', i.config)), '[]'::json)
          from agentesia_integracoes i where i.id_escritorio = $1::uuid) as integracoes,
       (select coalesce(json_agg(json_build_object('id', a.id::text, 'nome', a.nome, 'situacao', a.situacao, 'config', a.config,
                                                   'tem_numero', a.id_canal is not null) order by a.criado_em), '[]'::json)
          from agentesia_agentes a where a.id_escritorio = $1::uuid) as agentes,
       (select count(*) from agentesia_canais where id_escritorio = $1::uuid and ativo) as numeros
"""


def _lista(valor: Any) -> list[dict[str, Any]]:
    if isinstance(valor, str):
        valor = json.loads(valor)
    return valor if isinstance(valor, list) else []


async def calcular(pool: Any, id_escritorio: str) -> dict[str, Any]:
    """Os passos do escritório (6 ou 7: o roteiro só no plano com mídia), com o próximo a fazer e o total."""
    import asyncio
    # Uma consulta só (escritório, integrações, agentes, números e primeira mensagem) em paralelo com a do saldo: antes
    # eram 6 a 7 idas ao banco em sequência (~200 ms cada com o banco em us-west-2).
    linha, roteiro = await asyncio.gather(pool.fetchrow(_SQL_PASSOS, id_escritorio), _roteiro(pool, id_escritorio))
    escritorio = {"helena": linha["helena"]} if linha["existe"] else None
    config_escritorio = _obj(linha["config"]) if escritorio else {}
    integracoes = {r["tipo"]: {"situacao": r["situacao"], "config": _obj(r["config"])}
                   for r in _lista(linha["integracoes"])}
    agentes = [dict(r) | {"config": _obj(r["config"])} for r in _lista(linha["agentes"])]
    numeros = linha["numeros"] or 0

    passos: dict[str, dict[str, Any]] = {}

    def passo(codigo: str, situacao: str, detalhe: str, para: str | None, acao: str | None) -> None:
        passos[codigo] = {"codigo": codigo, "titulo": dict(PASSOS)[codigo], "situacao": situacao, "detalhe": detalhe,
                          "para": para, "acao": acao}

    # 1. Conta habilitada (mesma regra da tela Contas: sem marca, vale a Helena conectada).
    marca = _obj(config_escritorio.get("criar_agente"))
    habilitada = bool(marca.get("habilitado")) if marca else (escritorio is not None and escritorio["helena"] == "ok")
    passo("conta", "feito" if habilitada else "pendente",
          "a equipe LawChat habilitou a função de agente" if habilitada
          else "Fale com a equipe LawChat para habilitar", None if habilitada else INTEGRACOES,
          None if habilitada else "Ver integrações")

    # 2. WhatsApp conectado
    passo("whatsapp", "feito" if numeros else "pendente",
          f"{numeros} número(s) conectado(s)" if numeros
          else "conecte o WhatsApp do escritório na plataforma de atendimento",
          CANAIS, "Ver números" if numeros else "Conectar o número")

    # 3. CRM com as etapas da IA marcadas
    crm = (integracoes.get("crm") or {}).get("config") or {}
    por_tipo = crm.get("etapas_por_tipo") if isinstance(crm.get("etapas_por_tipo"), dict) else {}
    sem_uso = {t for t in (crm.get("etapas_sem_uso") or []) if t in TIPOS_CRM and t != "SDR"}
    marcadas = [t for t in TIPOS_CRM if por_tipo.get(t) or t in sem_uso]
    if crm.get("id_painel") and por_tipo.get("SDR") and len(marcadas) == len(TIPOS_CRM):
        resumo = f"painel {crm.get('titulo_painel') or 'escolhido'} com as {len(TIPOS_CRM) - len(sem_uso)} etapas marcadas"
        if sem_uso:
            resumo += f" ({len(sem_uso)} sem uso)"
        passo("crm", "feito", resumo, "/crm", "Ver o CRM")
    elif crm.get("id_painel"):
        passo("crm", "pendente", f"faltam {len(TIPOS_CRM) - len(marcadas)} etapa(s) para marcar no painel", "/crm", "Marcar etapas")
    else:
        passo("crm", "pendente", "crie o painel do CRM com as etapas sugeridas e marque cada uma aqui", "/crm", "Criar o CRM")

    # 4. Roteiro (só no plano com mídia)
    if roteiro is not None:
        pronto = roteiro.get("concluido")
        passo("roteiro", "feito" if pronto else "pendente",
              f"roteiro de {pronto} gravado" if pronto
              else "grave o roteiro ou use os áudios prontos (vídeos e áudios principais)", "/roteiros",
              "Ver roteiros" if pronto else "Escolher os áudios")

    # 5. Dados do escritório
    dados = _obj(config_escritorio.get("dados_escritorio"))
    if str(dados.get("nome") or "").strip():
        passo("dados", "feito", f"{dados['nome']}: valem para todos os agentes", None, "Editar dados")
    else:
        passo("dados", "pendente", "preencha uma vez os dados da firma: entram em todos os agentes", None, "Preencher dados")

    # 6. Primeiro agente ativado (agente sem número é sobra de produto excluído: não conta)
    # Com UM só produto de áudio com os áudios já escolhidos (021) e ainda não ativado, o botão leva direto à ativação dele
    # (rascunho: continua de onde parou).
    ligados = [a for a in agentes if a["situacao"] == "ativo"]
    com_numero = [a for a in agentes if a.get("tem_numero")]
    ativar = (roteiro or {}).get("ativar")
    if ligados:
        passo("produto", "feito", f"{ligados[0]['nome']} ligado", "/meus-produtos", "Meus agentes")
    elif ativar:
        passo("produto", "pendente",
              f"os áudios de {ativar['nome']} estão escolhidos: " + ("continue a ativação" if ativar["rascunho"] else "ative o agente"),
              f"/ativar/{ativar['slug']}" + ("?continuar=1" if ativar["rascunho"] else ""),
              "Continuar a ativação" if ativar["rascunho"] else "Ativar o agente")
    elif com_numero:
        passo("produto", "pendente", f"{com_numero[0]['nome']} criado, mas ainda desligado", "/meus-produtos", "Ativar")
    else:
        passo("produto", "pendente", "escolha um produto na Biblioteca e ative", "/biblioteca", "Abrir a Biblioteca")

    # 7. Follow-up ligado (nos agentes ligados)
    sem_followup = [a for a in ligados if not _followup_ligado(a["config"])]
    if not ligados:
        passo("followup", "pendente", "ligue um agente primeiro", "/meus-produtos", "Meus agentes")
    elif sem_followup:
        passo("followup", "pendente", f"desligado em {', '.join(a['nome'] for a in sem_followup[:3])}",
              f"/agentes/{sem_followup[0]['id']}/followup", "Ligar follow-up")
    else:
        passo("followup", "feito", "ligado em todos os agentes ativos", f"/agentes/{ligados[0]['id']}/followup", "Ver follow-up")

    lista = [passos[c] for c, _ in PASSOS if c in passos]
    # Guia de cada passo, número na linha e o que falta antes (só os passos que aparecem nesta conta).
    presentes = {p["codigo"]: i + 1 for i, p in enumerate(lista)}
    for p in lista:
        guia = GUIA[p["codigo"]]
        p.update(numero=presentes[p["codigo"]], porque=guia["porque"], como=list(guia["como"]), ganho=guia["ganho"],
                 minutos=guia["minutos"],
                 falta_antes=[presentes[c] for c in guia["depois_de"]
                              if c in presentes and passos[c]["situacao"] not in FEITOS])
    feitos = sum(1 for p in lista if p["situacao"] in FEITOS)
    proximo = next((p["codigo"] for p in lista if p["situacao"] not in FEITOS), None)
    return {"passos": lista, "feitos": feitos, "total": len(lista), "completo": proximo is None, "proximo": proximo}


async def de_todos(pool: Any) -> dict[str, dict[str, Any]]:
    """Progresso de cada escritório (coluna "Progresso" das Contas): feitos, total e os títulos que faltam.
    Até 2 escritórios ao mesmo tempo (cada um usa 2 conexões; o pool do painel é pequeno) (antes um depois do outro: N contas x idas ao banco em sequência)."""
    import asyncio
    import logging
    saida: dict[str, dict[str, Any]] = {}
    vagas = asyncio.Semaphore(2)

    async def um(id_escritorio: str) -> None:
        async with vagas:
            try:
                r = await calcular(pool, id_escritorio)
            except Exception:                           # uma conta com dado estranho não derruba a tabela
                logging.getLogger("agentesia").exception("falha nos primeiros passos de %s", id_escritorio)
                return
        saida[id_escritorio] = {"feitos": r["feitos"], "total": r["total"], "completo": r["completo"],
                                "faltam": [f"{p['titulo']}: {p['detalhe']}" for p in r["passos"] if p["situacao"] not in FEITOS]}

    ids = [linha["id"] for linha in await pool.fetch("select id::text as id from agentesia_escritorios order by criado_em")]
    await asyncio.gather(*(um(i) for i in ids))
    return {i: saida[i] for i in ids if i in saida}
