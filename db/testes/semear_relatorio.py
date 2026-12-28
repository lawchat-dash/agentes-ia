"""Uma conta inventada com um lead para cada situação que o relatório de atendimento aponta. Só para teste e tela local.

Nomes, frases e datas são inventados. Quem usa: tests/test_relatorios_atendimento_painel.py e a demonstração do painel.
"""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any

from app.gestao import atendimento_calculo as calculo

BRT = calculo.BRASILIA


def dia_base(hoje: date) -> date:
    """O primeiro de três dias úteis seguidos, já com uns dias de folga até hoje: as contas de expediente não mudam com a data do teste."""
    dia = hoje - timedelta(days=9)
    while not all(calculo.expediente(dia + timedelta(days=i)) == (calculo.ABRE, calculo.FECHA) for i in range(3)):
        dia -= timedelta(days=1)
    return dia


# (nome, chegada, etapa atual, passagens, falas, extras). Tempo em minutos desde as 9h do primeiro dia.
# fala: (minuto, autor, texto[, tipo]); autor "lembrete" é a mensagem automática de quem parou; "aviso" é a do sistema.
NOITE = 13 * 60                      # 22h do primeiro dia
CASOS: list[dict[str, Any]] = [
    {"nome": "Ana Modelo", "etapa": "contrato_assinado", "passou": [(8, "closer"), (15, "coleta_dados"), (22, "assinatura"), (60, "contrato_assinado")],
     "falas": [(0, "lead", "Oi, machuquei a mão numa máquina em 2022 e fiquei com sequela"), (0.4, "ia", "Oi, Ana! Sinto muito pelo que aconteceu. Você trabalhava registrada?"),
               (3, "lead", "Sim, com carteira assinada"), (3.3, "ia", "Certo. A mão ficou com menos força?"), (7, "lead", "Ficou sim, não fecho dois dedos"),
               (8, "ia", "Você tem um caso bom. Quer que eu explique como funciona?"), (12, "lead", "Quero"), (15, "ia", "Me passa seu nome completo para o contrato?"),
               (20, "lead", "Ana Modelo de Teste"), (22, "ia", "Pronto, o contrato está neste link. É só assinar com o dedo na tela."), (60, "lead", "Assinei!")],
     "contrato": (22, 60)},
    {"nome": "Bruno Modelo", "chegou": NOITE, "etapa": "assinatura", "passou": [(NOITE + 10, "closer"), (NOITE + 20, "coleta_dados"), (NOITE + 30, "assinatura")],
     "falas": [(NOITE, "lead", "Boa noite, caí da moto indo trabalhar"), (NOITE + 0.5, "ia", "Boa noite, Bruno! Ficou com alguma sequela?"),
               (NOITE + 5, "lead", "O joelho não dobra direito"), (NOITE + 10, "ia", "Entendi. Você tem um caso bom. Posso preparar o contrato?"),
               (NOITE + 20, "lead", "Pode sim"), (NOITE + 30, "ia", "Aqui está o link para assinar."), (NOITE + 34, "lead", "Vou ler com calma e te falo")],
     "contrato": (NOITE + 30, None)},
    {"nome": "Carla Modelo", "chegou": 60, "etapa": "closer", "passou": [(75, "closer")],
     "falas": [(60, "lead", "Queria saber do auxílio-acidente"), (60.5, "ia", "Claro, Carla! O que aconteceu com você?"), (66, "lead", "Quebrei o pé no serviço e ainda dói"),
               (70, "ia", "Você tem um caso bom. O escritório só recebe se você ganhar."), (74, "lead", "Quanto fica para vocês?"),
               (75, "ia", "Vou te explicar por áudio."), (75.2, "ia", "Explicação dos honorários", "audio"), (430, "lembrete", "Carla, conseguiu ouvir o áudio?")]},
    {"nome": "Davi Modelo", "chegou": 120, "etapa": "sdr", "estado": ("pausado", "sinal:ligacao_telefonica"),
     "falas": [(120, "lead", "Meu pai sofreu um acidente"), (120.4, "ia", "Sinto muito, Davi. Me conta o que aconteceu?"),
               (125, "lead", "Prefiro falar por telefone com uma pessoa, pode me ligar?")], "chamados": [(125.2, "sinal_ligacao_telefonica", True)]},
    {"nome": "Elisa Modelo", "chegou": 180, "etapa": "closer", "passou": [(190, "closer")], "estado": ("pausado", "humano_assumiu"),
     "falas": [(180, "lead", "Oi, tenho uma dúvida sobre o meu caso"), (180.4, "ia", "Oi, Elisa! Pode perguntar."), (186, "lead", "Já machuquei o ombro duas vezes, vale?"),
               (190, "ia", "Vale sim. Vou chamar a equipe para olhar com você."), (200, "humano", "Oi, Elisa, aqui é do escritório. Você tem os laudos?"),
               (215, "lead", "Tenho dois, posso mandar foto?")]},
    {"nome": "Fábio Modelo", "chegou": 240, "etapa": "sdr", "estado": ("pausado", "desativada_pela_equipe"),
     "falas": [(240, "lead", "Bom dia, vi o anúncio de vocês"), (240.4, "ia", "Bom dia, Fábio! Você sofreu algum acidente?"),
               (250, "lead", "Sim, no trabalho, em 2021. Tenho direito?")]},
    {"nome": "Gabi Modelo", "chegou": 300, "etapa": "closer", "passou": [(320, "closer")],
     "falas": [(300, "lead", "Oi, quero ir aí conversar"), (300.4, "ia", "Oi, Gabi! Vou avisar a equipe."), (310, "lead", "Qual é o endereço de vocês?"),
               (310.4, "ia", "A equipe já te passa o endereço e o horário."), (1560, "humano", "Oi, Gabi! Podemos marcar para quinta?"), (1565, "lead", "Combinado, obrigada")],
     "chamados": [(310.5, "sinal_atendimento_presencial", True)]},
    {"nome": "Hugo Modelo", "chegou": 30, "etapa": "closer", "passou": [(45, "closer")],
     "falas": [(30, "lead", "Perdi parte da audição na fábrica"), (30.4, "ia", "Sinto muito, Hugo. Você tem o exame?"), (35, "humano", "Oi, Hugo! Vou te ajudar daqui. Me manda o exame?"),
               (40, "lead", "Mandei o exame, conseguem ver?"), (260, "humano", "Vi sim, está ótimo."), (262, "lead", "Que bom, obrigado")]},
    {"nome": "Iara Modelo", "chegou": 90, "etapa": "desqualificado", "passou": [(100, "desqualificado")], "estado": ("encerrado", "desqualificado"),
     "falas": [(90, "lead", "Já recebo auxílio-acidente e queria aumentar"), (90.4, "ia", "Entendi, Iara. Como você já recebe, não conseguimos seguir."), (100, "lead", "Ah, tá bom")]},
    {"nome": "Kátia Modelo", "chegou": 95, "etapa": "sdr", "falas": [(95, "lead", "Apertei errado, desculpa")], "marcas": ["engano"]},
    {"nome": "Luan Modelo", "chegou": -1500, "etapa": "contrato_assinado", "passou": [(-1490, "closer"), (-1480, "coleta_dados"), (-1470, "assinatura"), (-1400, "contrato_assinado")],
     "falas": [(-1500, "lead", "Sofri um acidente e quero ajuda"), (-1499.6, "ia", "Claro, Luan. Me conta?"), (-1490, "lead", "Cortei a mão na serra"),
               (-1470, "ia", "O contrato está neste link."), (-1400, "lead", "Assinei"), (200, "lead", "Já deram entrada no meu processo?")],
     "contrato": (-1470, -1400), "estado": ("pausado", "desativada_pela_equipe")},
    {"nome": "Marta Modelo", "chegou": 150, "etapa": "sdr",
     "falas": [(150, "lead", "Meu acidente foi em 2020, de carro"), (150.4, "ia", "Entendi, Marta. Em que ano foi o acidente?"), (155, "lead", "2020, já falei"),
               (155.4, "ia", "Obrigada. Você trabalhava na época?"), (160, "lead", "Sim, registrada")],
     "erro": {"em": 150.4, "causa": "Perguntou o que o lead já tinha dito", "gravidade": "media", "lead_disse": "Meu acidente foi em 2020, de carro",
              "ia_disse": "Em que ano foi o acidente?", "por_que": "A lead contou o ano na primeira mensagem e recebeu a mesma pergunta."}},
    {"nome": "Nina Modelo", "chegou": 200, "etapa": "sdr",
     "falas": [(200, "lead", "Oi"), (200.3, "ia", "Oi! Aqui é a Júlia, do escritório. Como posso te ajudar?"), (560, "lembrete", "Oi! Ainda posso te ajudar?"),
               (600, "lead", "Oi, sofri uma queda"), (600.4, "ia", "Sinto muito. Quando foi?"), (605, "lead", "Ano passado, na escada")]},
    {"nome": "Olga Modelo", "chegou": 210, "etapa": "sdr", "falas": [(210, "lead", "Quero saber mais"), (210.3, "ia", "Oi! Aqui é a Júlia, do escritório. O que aconteceu com você?")]},
]


async def agente_de_teste(pool: Any, escritorio: str, nome: str = "Júlia") -> tuple[str, str, dict[str, str]]:
    """(agente, canal, {etapa: id}) sem passar pela API do painel."""
    canal = str(await pool.fetchval(
        "insert into agentesia_canais (id_escritorio, id_canal_helena, numero_normalizado, tipo) values ($1::uuid, $2, $3, 'oficial') returning id",
        escritorio, "canal-" + uuid.uuid4().hex[:10], "55119" + str(uuid.uuid4().int)[:8]))
    agente = str(await pool.fetchval(
        """insert into agentesia_agentes (id_escritorio, id_canal, nome, produto, modo, situacao) values ($1::uuid, $2::uuid, $3, 'auxilio_acidente', 'producao', 'ativo')
           returning id""", escritorio, canal, nome))
    etapas = {}
    for i, codigo in enumerate(("sdr", "closer", "coleta_dados", "assinatura", "contrato_assinado", "desqualificado")):
        etapas[codigo] = str(await pool.fetchval(
            """insert into agentesia_agente_etapas (id_agente, codigo, ordem, principal) values ($1::uuid, $2, $3, $4)
               on conflict (id_agente, codigo) do update set ordem = excluded.ordem returning id""", agente, codigo, i, i == 0))
    return agente, canal, etapas


async def semear(pool: Any, escritorio: str, base: date, casos: list[dict[str, Any]] | None = None, agente: str | None = None, canal: str | None = None) -> dict[str, str]:
    """Põe os casos na conta, com as 9h de `base` como minuto zero. Devolve {nome do lead: id}."""
    if agente and canal:
        etapas = {r["codigo"]: str(r["id"]) for r in await pool.fetch("select id, codigo from agentesia_agente_etapas where id_agente = $1::uuid", agente)}
    else:
        agente, canal, etapas = await agente_de_teste(pool, escritorio)
    zero = datetime.combine(base, time(9), BRT)
    em = lambda minuto: zero + timedelta(minutes=minuto)                                    # noqa: E731
    ids: dict[str, str] = {}
    for caso in CASOS if casos is None else casos:
        chegou, falas = em(caso.get("chegou", 0)), caso["falas"]
        estado, motivo = caso.get("estado", ("ativo", None))
        contato = await pool.fetchval(
            "insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado, criado_em) values ($1::uuid, $2, $3, $4) returning id",
            escritorio, caso["nome"], "55119" + str(uuid.uuid4().int)[:8], chegou)
        lead = str(await pool.fetchval(
            """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, estado, motivo_estado, id_sessao_helena, criado_em, atualizado_em)
               values ($1::uuid, $2, $3::uuid, $4::uuid, $5::uuid, $6, $7, $8, $9, $10) returning id""",
            escritorio, contato, canal, agente, etapas[caso["etapa"]], estado, motivo, str(uuid.uuid4()), chegou, em(falas[-1][0])))
        ids[caso["nome"]] = lead
        turno = await pool.fetchval(
            """insert into agentesia_turnos (id_escritorio, id_lead, modo, etapa_antes, etapa_depois, situacao, iniciado_em, concluido_em)
               values ($1::uuid, $2::uuid, 'producao', 'sdr', $3, 'respondido', $4, $4) returning id""", escritorio, lead, caso["etapa"], chegou)
        for minuto, autor, texto, *tipo in falas:
            da_ia = autor in ("ia", "lembrete")
            await pool.execute(
                """insert into agentesia_mensagens (id_escritorio, id_lead, id_turno, autor, tipo, texto, enviada_em, situacao_envio)
                   values ($1::uuid, $2::uuid, $3, $4, $5, $6, $7, $8)""", escritorio, lead, turno if autor == "ia" else None, "ia" if da_ia else autor,
                tipo[0] if tipo else "texto", texto, em(minuto), "recebida" if autor == "lead" else "enviada")
            if autor == "lembrete":
                await pool.execute(
                    """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, situacao, enviado_em)
                       values ($1::uuid, $2::uuid, $3::uuid, 0, $4, $5, 'enviado', $5)""", escritorio, lead, agente, chegou, em(minuto))
        antes = None
        for minuto, etapa in [(caso.get("chegou", 0), "sdr"), *caso.get("passou", [])]:
            await pool.execute("insert into agentesia_lead_etapas (id_escritorio, id_lead, etapa_de, etapa_para, origem, criado_em) values ($1::uuid, $2::uuid, $3, $4, $5, $6)",
                               escritorio, lead, antes, etapa, "entrada" if antes is None else "ia", em(minuto))
            antes = etapa
        for minuto, tipo, pausa in caso.get("chamados", []):
            await _evento(pool, escritorio, lead, tipo, em(minuto), {"pausa": pausa})
        for tipo in caso.get("marcas", []):
            await _evento(pool, escritorio, lead, tipo, chegou, {})
        if k := caso.get("contrato"):
            await pool.execute(
                """insert into agentesia_contratos (id_escritorio, id_lead, versao, situacao, dados, dados_hash, gerado_em, assinado_em, lead_assinou_em, criado_em)
                   values ($1::uuid, $2::uuid, 1, $3, '{}', $4, $5, $6, $6, $5)""", escritorio, lead, "assinado" if k[1] is not None else "gerado", uuid.uuid4().hex,
                em(k[0]), em(k[1]) if k[1] is not None else None)
        if erro := caso.get("erro"):
            await _evento(pool, escritorio, lead, "erro_auditado", em(erro["em"]), {**erro, "quando": em(erro["em"]).isoformat()})
    return ids


async def _evento(pool: Any, escritorio: str, lead: str, tipo: str, em: datetime, detalhe: dict[str, Any]) -> None:
    await pool.execute(
        """insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao, detalhe, criado_em)
           values ($1::uuid, $2::uuid, $3, 'info', 'lawchat', $3, $4::jsonb, $5)""", escritorio, lead, tipo, json.dumps(detalhe, ensure_ascii=False), em)
