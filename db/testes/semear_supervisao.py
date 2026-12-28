"""Demonstração da aba Atendimento (supervisão): leads fictícios em todas as situações, com conversa, passagem para a
equipe, contrato e follow-up. Só para teste local. Nomes, telefones e frases são inventados.

Roda depois de `semear_demo usuario` e `semear_demo painel`, com o servidor do painel DESLIGADO (o PGlite aceita uma
conexão por vez):
  python -m db.testes.semear_supervisao            # conta média: 16 esperando uma pessoa
  python -m db.testes.semear_supervisao cheia      # conta grande: 90 esperando, para ver a tela no aperto
  python -m db.testes.semear_supervisao vazia      # conta em dia: ninguém esperando

DEMO_BANCO muda o endereço do banco (padrão: o da semear_demo). DEMO_CANAL=nao_oficial tira o aviso das 24 h (o número da
demonstração é oficial). Rodar de novo troca os leads da demonstração.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import uuid

import asyncpg

from db.testes import semear_demo

BANCO = os.environ.get("DEMO_BANCO", semear_demo.BANCO)
H, D = 60, 1440                                  # minutos em uma hora e em um dia
ETAPAS = (("sdr", 1), ("periododegraca", 2), ("closer", 3), ("contratos", 4), ("assinatura", 5),
          ("contrato_assinado", 6), ("desqualificado", 7))

QUALIFICADO = {"acidente_ano": 2021, "acidente_descricao": "queda de moto indo para o trabalho", "vinculo_na_data": "clt",
               "sequela": "sim", "tem_advogado_no_caso": "nao"}
ACEITOU = QUALIFICADO | {"aceite_honorarios": "sim"}
QUASE = ACEITOU | {"nome_completo": "Nome Completo de Teste", "cpf": "529.982.247-25", "cep": "01001-000",
                   "endereco": "Praça da Sé", "bairro": "Sé", "cidade": "São Paulo", "uf": "SP"}

# (nome, etapa, estado, motivo, evento da passagem, fatos, contrato, [(autor, texto, há quantos minutos)])
# contrato: None | ("gerado", minutos) | ("erro", minutos, causa) | ("assinado", gerado há, assinado há)
Lead = tuple
ESPERANDO: list[Lead] = [
    ("Lindomar Esteves", "sdr", "pausado", "sinal:analise_humana", "risco_a_vida", {"acidente_ano": 2022, "acidente_descricao": "queda de andaime"}, None,
     [("lead", "não tô aguentando mais, perdi a vontade de viver", 30 * H + 2),
      ("ia", "Sinto muito que você esteja passando por isso. O CVV atende de graça, a qualquer hora, no 188.", 30 * H)]),
    ("Marta Aparecida Nunes", "assinatura", "pausado", "sinal:dificuldade_assinatura", "sinal_dificuldade_assinatura", ACEITOU,
     ("gerado", 3 * H), [("ia", "Prontinho! Segue o link do seu contrato para assinar pelo celular.", 3 * H),
                         ("lead", "abri aqui mas não aparece onde eu assino", 2 * H + 20)]),
    ("Edilson Prado", "contratos", "pausado", "contrato_correcao_repetida", "contrato_correcao_repetida", QUASE, None,
     [("ia", "Confere os dados pra mim: Praça da Sé, São Paulo. Está certo?", 6 * H), ("lead", "o número da casa tá errado de novo", 5 * H + 10)]),
    ("Rosilene Farias", "closer", "pausado", "sinal:ligacao_telefonica", "sinal_ligacao_telefonica", QUALIFICADO, None,
     [("ia", "Nossos honorários são 30% do que você receber, só no final.", 55), ("lead", "prefiro que alguém me ligue pra explicar", 42)]),
    ("José Hélio Barreto", "sdr", "pausado", "sinal:nao_sabe_ler", "sinal_nao_sabe_ler",
     {"acidente_ano": 2019, "acidente_descricao": "corte na mão com serra"}, None,
     [("ia", "Me conta como foi o acidente?", 27 * H), ("lead", "não sei ler direito, manda áudio por favor", 26 * H)]),
    ("Cleide Matos", "sdr", "pausado", "sinal:analise_humana", "sinal_analise_humana", QUALIFICADO, None,
     [("ia", "Entendi. Vou pedir para a equipe olhar o seu caso com calma.", 3 * H + 5), ("lead", "tá bom, fico aguardando", 3 * H)]),
    ("Antônio Reginaldo Lima", "sdr", "pausado", "sinal:analise_humana", "sinal_analise_humana", QUALIFICADO, None,
     [("lead", "eu trabalhava sem carteira mas tenho testemunha", 28 * H + 4), ("ia", "Obrigada! A equipe vai analisar e te chama por aqui.", 28 * H)]),
    ("Sueli Drumond", "sdr", "pausado", "sinal:outro_beneficio", "sinal_outro_beneficio", {}, None,
     [("ia", "Oi! Aqui é a Júlia, do escritório. Como posso te ajudar?", 2 * D + 40), ("lead", "queria ver sobre pensão da minha mãe", 2 * D + 30)]),
    ("Valdir Custódio", "sdr", "pausado", "sinal:atendimento_presencial", "sinal_atendimento_presencial",
     {"acidente_ano": 2020, "sequela": "sim"}, None,
     [("ia", "Você ficou com alguma sequela?", 3 * D + 60), ("lead", "fiquei. posso ir aí no escritório levar os papéis?", 3 * D + 50)]),
    ("Ivone Pacheco", "sdr", "pausado", "sinal:cliente_antigo", "sinal_cliente_antigo", {}, None,
     [("ia", "Oi! Como posso te ajudar hoje?", 4 * D + 20), ("lead", "já sou cliente de vocês, quero saber do meu processo", 4 * D)]),
    ("Gilmar Teodoro", "closer", "pausado", "sinal:quer_videochamada", "sinal_quer_videochamada", QUALIFICADO, None,
     [("ia", "Posso te explicar os próximos passos por aqui mesmo.", 26 * H + 30), ("lead", "dá pra fazer chamada de vídeo?", 26 * H + 12)]),
    ("Genésio Lima", "closer", "pausado", "sinal:muitas_objecoes", "sinal_muitas_objecoes", QUALIFICADO, None,
     [("ia", "Só paga no final, e só se der certo.", 21 * H + 8), ("lead", "mas e se demorar anos?", 21 * H + 3),
      ("lead", "meu cunhado pagou e não recebeu nada", 21 * H), ("lead", "alguém pode me explicar?", 20 * H + 50)]),
    ("Dalva Siqueira", "closer", "pausado", "desativada_pela_equipe", None, QUALIFICADO, None,
     [("humano", "Oi Dalva, aqui é a Paula do escritório.", 8 * H), ("lead", "oi Paula, e aí, dá pra seguir?", 6 * H)]),
    ("Osvaldo Peixoto", "sdr", "pausado", "desativada_pela_equipe", None, {"acidente_ano": 2018}, None,
     [("humano", "Seu Osvaldo, me manda uma foto do laudo?", 2 * D + 5 * H), ("lead", "mandei agora, chegou?", 2 * D)]),
    ("Neide Alcântara", "sdr", "pausado", "sinal:lead_hostil", "sinal_lead_hostil", {}, None,
     [("ia", "Me conta um pouco do que aconteceu?", 5 * D + 30), ("lead", "vocês só enrolam, quero falar com gente", 5 * D)]),
    ("Paulo Roberto Assis", "periododegraca", "pausado", "sinal:analise_humana", "sinal_analise_humana", QUALIFICADO, None,
     [("ia", "Em que mês você saiu da empresa?", 6 * D + 20), ("lead", "acho que foi em março, não lembro certo", 6 * D)]),
]
# Há mais de 7 dias: ficam no grupo recolhido.
ANTIGOS: list[Lead] = [
    ("Terezinha Vilela", "sdr", "pausado", "sinal:analise_humana", "sinal_analise_humana", QUALIFICADO, None,
     [("ia", "A equipe vai olhar o seu caso.", 9 * D + 10), ("lead", "ok obrigada", 9 * D)]),
    ("Genival Rocha", "sdr", "pausado", "desativada_pela_equipe", None, {}, None,
     [("humano", "Boa tarde, seu Genival!", 12 * D + 30), ("lead", "boa tarde", 12 * D)]),
]
# A IA cuida, mas o contrato está parado: vale uma mão da equipe.
CONTRATOS: list[Lead] = [
    ("Fátima Rezende", "assinatura", "ativo", None, None, ACEITOU, ("gerado", 7 * H),
     [("lead", "vou assinar mais tarde", 7 * H - 10), ("ia", "Combinado! Qualquer dúvida na hora de assinar, me chama.", 7 * H - 12)]),
    ("Raimundo Nonato Alves", "assinatura", "ativo", None, None, ACEITOU, ("gerado", 25 * H),
     [("ia", "Segue o link do contrato para você assinar.", 25 * H), ("ia", "Conseguiu abrir o contrato?", 20 * H)]),
    ("Marcos Vinhal", "assinatura", "ativo", None, "pausa_temporaria", ACEITOU, ("gerado", 6 * H),
     [("lead", "vou ler com a minha esposa e te falo amanhã", 5 * H), ("ia", "Combinado! Leiam com calma, amanhã a gente se fala.", 5 * H - 2)]),
    ("Luzia Brandão", "contratos", "ativo", None, None, QUASE, None,
     [("lead", "peraí que vou pegar o comprovante", 9 * H + 4), ("ia", "Sem pressa! Só falta o número da casa.", 9 * H)]),
    ("Wagner Teles", "contratos", "ativo", None, None, QUASE | {"numero_casa": "120"}, ("erro", 5 * H, "dados"),
     [("lead", "pode mandar o contrato", 5 * H + 3), ("ia", "Perfeito, estou preparando aqui.", 5 * H)]),
    # contrato feito pela equipe, fora da IA: só o card do CRM (CARDS) diz que falta assinar
    ("Ademir Fontoura", "sdr", "pausado", "desativada_pela_equipe", None, QUALIFICADO, None,
     [("lead", "pode mandar então", 2 * D + 30), ("humano", "Enviei o contrato, seu Ademir. Me avisa quando assinar.", 2 * D)]),
]
CARDS = {"Ademir Fontoura": "assinatura"}         # a equipe moveu o card à mão; a etapa da IA ficou para trás
# A equipe está falando agora: ninguém esperando.
COM_A_EQUIPE: list[Lead] = [
    ("Simone Arruda", "closer", "pausado", "humano_assumiu", None, QUALIFICADO, None,
     [("lead", "e se eu perder, pago alguma coisa?", 25), ("humano", "Não paga nada, Simone. Só se der certo.", 18)]),
    ("Adauto Meireles", "sdr", "pausado", "sinal:analise_humana", "sinal_analise_humana", QUALIFICADO, None,
     [("ia", "Vou chamar a equipe para te ajudar.", 5 * H), ("humano", "Seu Adauto, analisei aqui e dá para seguir sim!", 3 * H)]),
]
# A IA conversando agora ou nas últimas horas.
COM_A_IA: list[Lead] = [
    ("Patrícia Lemos", "sdr", "ativo", None, None, {"acidente_ano": 2022, "acidente_descricao": "queda de escada", "sequela": "sim"}, None,
     [("ia", "Você trabalhava registrada na época?", 4), ("lead", "sim, com carteira assinada", 1)]),
    ("Juliano Sampaio", "closer", "ativo", None, None, QUALIFICADO, None,
     [("lead", "quanto vocês cobram?", 3), ("ia", "São 30% do que você receber, só no final e só se der certo.", 2)]),
    ("Creusa Batista", "contratos", "ativo", None, None, ACEITOU | {"nome_completo": "Creusa Batista", "cpf": "529.982.247-25"}, None,
     [("ia", "Me passa o seu CEP, por favor?", 6), ("lead", "01001-000", 5), ("ia", "Achei: Praça da Sé. Qual o número da casa?", 4)]),
    ("Everton Quintana", "sdr", "ativo", None, None, {"acidente_ano": 2023}, None,
     [("lead", "bati o carro na estrada", 12), ("ia", "Sinto muito, Everton. Você ficou com alguma sequela?", 11)]),
    ("Marlene Couto", "sdr", "ativo", None, None, {}, None,
     [("lead", "vi o anúncio de vocês", 20), ("ia", "Oi, Marlene! Aqui é a Júlia. Você sofreu algum acidente?", 19)]),
    ("Nilton Bragança", "sdr", "ativo", None, None, {"acidente_ano": 2017, "acidente_descricao": "máquina na fábrica"}, None,
     [("lead", "perdi parte do dedo", 48), ("ia", "Entendi. Isso atrapalha você no trabalho hoje?", 47)]),
    ("Regiane Toledo", "sdr", "ativo", None, None, {"acidente_ano": 2021}, None,
     [("lead", "foi em casa mesmo", 2 * H), ("ia", "Certo. E você estava trabalhando registrada nessa época?", 2 * H - 1)]),
    ("Benedito Salles", "closer", "ativo", None, None, QUALIFICADO, None,
     [("lead", "vou falar com a minha esposa", 5 * H), ("ia", "Claro! Fico à disposição para tirar as dúvidas dela também.", 5 * H - 1)]),
    ("Kátia Fagundes", "sdr", "ativo", None, None, {}, None,
     [("lead", "oi", 9 * H), ("ia", "Oi, Kátia! Me conta: você sofreu algum acidente?", 9 * H - 1)]),
    ("Damião Correia", "sdr", "ativo", None, None, {"acidente_ano": 2016}, None,
     [("lead", "quebrei a perna", 14 * H), ("ia", "Ficou com alguma dificuldade para andar?", 14 * H - 1)]),
    ("Zuleica Monteiro", "sdr", "ativo", None, None, {}, None,
     [("lead", "quero saber se tenho direito", 20 * H), ("ia", "Vamos ver juntas! Quando foi o acidente?", 20 * H - 1)]),
]
FECHADOS: list[Lead] = [
    ("Helena Vasques", "contrato_assinado", "encerrado", "contrato_assinado", None, ACEITOU, ("assinado", 4 * H, 2 * H),
     [("lead", "assinei!", 2 * H), ("ia", "Recebemos o seu contrato. Obrigada pela confiança!", 2 * H - 1)]),
    ("Clóvis Andrade", "contrato_assinado", "encerrado", "contrato_assinado", None, ACEITOU, ("assinado", 6 * H, 5 * H),
     [("lead", "pronto", 5 * H), ("ia", "Tudo certo com o seu contrato!", 5 * H - 1)]),
    ("Jurema Pinto", "desqualificado", "encerrado", "desqualificado:fim", None, {}, None,
     [("lead", "nunca trabalhei registrada", 3 * H), ("ia", "Nesse caso não conseguimos seguir. Obrigada pelo contato!", 3 * H - 1)]),
]
NOMES = ("Ana", "Bruno", "Célia", "Dirceu", "Elza", "Flávio", "Glória", "Hamilton", "Irene", "Jair", "Lúcia", "Mauro", "Nair", "Orlando",
         "Quitéria", "Ronaldo", "Sônia", "Tadeu", "Vera", "Wilson")
SOBRENOMES = ("Amorim", "Bastos", "Camargo", "Dantas", "Evangelista", "Freitas", "Guedes", "Hipólito", "Jardim", "Leal", "Macedo", "Novaes",
              "Queiroz", "Rangel", "Seabra", "Tavares", "Uchoa", "Viana")


def _seguindo(quantos: int, sorteio: random.Random) -> list[Lead]:
    """Leads que pararam de responder e estão no follow-up (concluídos)."""
    saida = []
    for _ in range(quantos):
        minutos = sorteio.randint(26 * H, 9 * D)
        etapa, fatos = sorteio.choice((("sdr", {}), ("sdr", {"acidente_ano": 2020}), ("closer", QUALIFICADO)))
        saida.append((f"{sorteio.choice(NOMES)} {sorteio.choice(SOBRENOMES)}", etapa, "ativo", "followup", None, fatos, None,
                      [("lead", "oi, vi o anúncio", minutos + 3), ("ia", "Oi! Me conta o que aconteceu?", minutos)]))
    return saida


def _fila_grande(quantos: int, sorteio: random.Random) -> list[Lead]:
    moldes = [x for x in ESPERANDO if x[1] in ("sdr", "closer") and x[4] != "risco_a_vida"]
    saida = []
    for _ in range(quantos):
        nome = f"{sorteio.choice(NOMES)} {sorteio.choice(SOBRENOMES)}"
        molde = sorteio.choice(moldes)
        desloca = sorteio.randint(0, 6 * D)
        saida.append((nome, *molde[1:7], [(a, t, m + desloca) for a, t, m in molde[7]]))
    return saida


def sessao_de(nome: str, n: int) -> str:
    """O atendimento de cada lead tem sempre o mesmo id: a plataforma de mentira pode responder diferente para um deles."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"demonstracao:{nome}:{n}"))


async def _gravar(c: asyncpg.Connection, esc: uuid.UUID, agente: asyncpg.Record, etapas: dict[str, uuid.UUID], lead: Lead, n: int) -> None:
    nome, etapa, estado, motivo, evento, fatos, contrato, falas = lead
    seguindo = motivo == "followup"
    contato = await c.fetchval("insert into agentesia_contatos (id_escritorio, nome, telefone_normalizado) values ($1, $2, $3) returning id",
                               esc, nome, f"55119{70000000 + n}")
    ultimo = {quem: min((m for a, _t, m in falas if a == quem), default=None) for quem in ("lead", "ia")}
    inicio = max(m for _a, _t, m in falas) + 30
    id_lead = await c.fetchval(
        """insert into agentesia_leads (id_escritorio, id_contato, id_canal, id_agente, id_etapa, estado, motivo_estado, pausado_ate,
                                        id_sessao_helena, ultima_mensagem_lead_em, ultima_resposta_ia_em, criado_em)
           values ($1, $2, $3, $4, $5, $6, $7, case when $7 = 'humano_assumiu' then now() + interval '20 minutes' end, $8,
                   now() - make_interval(mins => $9::int), now() - make_interval(mins => $10::int), now() - make_interval(mins => $11::int))
           returning id""",
        esc, contato, agente["id_canal"], agente["id"], etapas[etapa], estado, None if seguindo else motivo, sessao_de(nome, n),
        ultimo["lead"], ultimo["ia"], inicio)
    turno = await c.fetchval(
        """insert into agentesia_turnos (id_escritorio, id_lead, modo, situacao, iniciado_em, concluido_em)
           values ($1, $2, 'producao', 'respondido', now() - make_interval(mins => $3::int), now() - make_interval(mins => $3::int)) returning id""",
        esc, id_lead, ultimo["ia"] if ultimo["ia"] is not None else inicio - 30)
    for autor, texto, minutos in falas:
        await c.execute("""insert into agentesia_mensagens (id_escritorio, id_lead, id_turno, autor, tipo, texto, enviada_em, situacao_envio)
                           values ($1, $2, $3, $4, 'texto', $5, now() - make_interval(mins => $6::int), $7)""",
                        esc, id_lead, turno if autor == "ia" else None, autor, texto, minutos, "recebida" if autor == "lead" else "enviada")
    for chave, valor in fatos.items():
        await c.execute("insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, fonte) values ($1, $2, $3, $4::jsonb, 'extrator')",
                        esc, id_lead, chave, json.dumps(valor, ensure_ascii=False))
    if evento:
        await c.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, detalhe, criado_em)
                           values ($1, $2, $3, 'aviso', 'lead', $5::jsonb, now() - make_interval(mins => $4::int))""",
                        esc, id_lead, evento, min(m for _a, _t, m in falas if _a != "humano"),
                        '{"horas": 26}' if evento == "pausa_temporaria" else None)       # pediu um tempo: ninguém cobra até lá
    if contrato:
        await c.execute(
            """insert into agentesia_contratos (id_escritorio, id_lead, versao, situacao, dados, dados_hash, link, gerado_em, causa_erro, erro,
                                                lead_assinou_em, assinado_em, criado_em)
               values ($1, $2, 1, $3, '{}', $4, $5, case when $3 <> 'erro' then now() - make_interval(mins => $6::int) end, $7, $7,
                       now() - make_interval(mins => $8::int), now() - make_interval(mins => $8::int), now() - make_interval(mins => $6::int))""",
            esc, id_lead, contrato[0], uuid.uuid4().hex, "https://exemplo.test/contrato", contrato[1],
            contrato[2] if contrato[0] == "erro" else None, contrato[2] if contrato[0] == "assinado" else None)
    if nome in CARDS:
        await c.execute("""insert into agentesia_crm_espelho (id_escritorio, id_card_helena, id_painel_helena, etapa_titulo, fase, id_lead, atualizado_em_helena)
                           values ($1, $2, 'demonstracao', $3, $3, $4, now())""", esc, str(uuid.uuid4()), CARDS[nome], id_lead)
    if seguindo:
        await c.execute("""insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, detalhe, criado_em)
                           values ($1, $2, 'lead_concluido', 'info', 'lawchat', '{"motivo": "sem_interacao"}', now() - make_interval(mins => $3::int))""",
                        esc, id_lead, max(1, ultimo["ia"] - 24 * H))
        await c.execute("""insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
                           values ($1, $2, $3, $4, now() - make_interval(mins => $5::int), now() + make_interval(mins => $6::int))""",
                        esc, id_lead, agente["id"], n % 5, ultimo["ia"], 30 + (n * 47) % 900)


async def semear(tamanho: str = "media") -> dict[str, int]:
    sorteio = random.Random(27)
    grupos = {"esperando": ESPERANDO + ANTIGOS, "contratos": CONTRATOS, "equipe": COM_A_EQUIPE, "ia": COM_A_IA, "fechados": FECHADOS,
              "followup": _seguindo(16, sorteio)}
    if tamanho == "cheia":
        grupos["esperando"] = ESPERANDO + ANTIGOS + _fila_grande(76, sorteio)
        grupos["followup"] = _seguindo(120, sorteio)
    elif tamanho == "vazia":
        grupos["esperando"], grupos["contratos"] = [], []
    c = await asyncpg.connect(BANCO, statement_cache_size=0)
    try:
        await c.execute("update agentesia_usuarios set trocar_senha = false where email = $1", semear_demo.EMAIL)
        esc = await c.fetchval("select id from agentesia_escritorios where nome = 'Escritório Demo'")
        agente = await c.fetchrow("select id, id_canal from agentesia_agentes where id_escritorio = $1 order by criado_em limit 1", esc)
        await c.execute("update agentesia_agentes set situacao = 'ativo', modo = 'producao' where id = $1", agente["id"])
        await c.execute("update agentesia_canais set tipo = $2 where id = $1", agente["id_canal"], os.environ.get("DEMO_CANAL", "oficial"))
        for codigo, ordem in ETAPAS:
            await c.execute("insert into agentesia_agente_etapas (id_agente, codigo, ordem) values ($1, $2, $3) on conflict (id_agente, codigo) do nothing",
                            agente["id"], codigo, ordem)
        etapas = {r["codigo"]: r["id"] for r in await c.fetch("select id, codigo from agentesia_agente_etapas where id_agente = $1", agente["id"])}
        await c.execute("delete from agentesia_crm_espelho where id_escritorio = $1 and id_painel_helena = 'demonstracao'", esc)
        await c.execute("delete from agentesia_leads where id_escritorio = $1", esc)
        await c.execute("delete from agentesia_contatos where id_escritorio = $1", esc)
        n = 0
        for leads in grupos.values():
            for lead in leads:
                n += 1
                await _gravar(c, esc, agente, etapas, lead, n)
    finally:
        c.terminate()                            # o close() do PGlite não responde
    return {nome: len(leads) for nome, leads in grupos.items()}


if __name__ == "__main__":
    print("leads da supervisão:", asyncio.run(semear(sys.argv[1] if len(sys.argv) > 1 else "media")))
