"""O follow-up marcado pela equipe no painel de comandos (app/comandos/followup.py, app/followup/servico.agendar_pela_equipe).

O que este arquivo segura:
  - paridade: o painel só aceita o que o disparador manda, e o que ele recusa é o que o disparador cancelaria, pelo mesmo
    motivo. Regra nova no disparador sem par no painel quebra aqui;
  - o dia marcado é ordem: nem o pedido de espera do lead, nem a decisão da IA, nem a cadência nova o empurram;
  - a mensagem pronta sai pelo Mensagem Agendada, uma vez, e segura o follow-up da IA;
  - cancelar tira da fila o que foi escolhido.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.canal.helena_conta import HelenaConta
from app.comandos import followup
from app.comandos.base import quando
from app.followup import regras, servico
from app.modelo import ModeloFalso
from tests.test_comandos import Painel, agora, painel, pg  # noqa: F401 - painel é a fixture

ENVIA = {"funcao": "enviar_followup", "horas": None, "motivo": "", "orientacao": ""}
ADIA = {"funcao": "adiar_followup", "horas": 48, "motivo": "melhor esperar", "orientacao": ""}


class WhatsApp:
    """A Helena falsa: guarda o que sairia para o lead."""

    def __init__(self) -> None:
        self.textos: list[str] = []

    def __call__(self, pedido: httpx.Request) -> httpx.Response:
        corpo = json.loads(pedido.content or b"{}")
        if pedido.url.path.endswith("/message"):
            self.textos.append(corpo.get("text", ""))
        return httpx.Response(200, json={"id": f"wa-{len(self.textos)}-{id(self)}"})

    def disparador(self, painel: Painel, *, decide: Any = ENVIA, escreve: str = "Oi! Podemos seguir com o seu caso?") -> servico.Disparador:
        modelo = ModeloFalso({"followup_decisor": decide, "followup": {"mensagens": [escreve]}})
        return servico.Disparador(painel.pool, modelo, "https://api.helena.falsa", helena_por_token=lambda t, u: HelenaConta(
            t, u, httpx.AsyncClient(transport=httpx.MockTransport(self))))


async def com_whatsapp(painel: Painel, **config: Any) -> dict[str, Any]:
    conta = await painel.conta(**config)
    segredo = await painel.pool.fetchval("select vault.create_secret('token-do-cofre', 'teste comandos')")
    await painel.pool.execute(
        "insert into agentesia_integracoes (id_escritorio, tipo, id_segredo_vault, situacao) values ($1::uuid, 'helena', $2, 'ok')",
        conta["id"], segredo)
    return conta


async def conversa(painel: Painel, conta: dict[str, Any], *falas: tuple[str, str], ha_min: float = 90, **lead: Any) -> dict[str, str]:
    """Um lead com estas falas, uma por minuto, a última há `ha_min` minutos."""
    novo = await painel.lead(conta, **lead)
    for i, (autor, texto) in enumerate(falas):
        await painel.mensagem(novo, autor, texto, ha_min + len(falas) - 1 - i, tratada=True)
    return novo


async def na_hora(painel: Painel, id_lead: str) -> None:
    """O tempo passou: o follow-up marcado venceu (os de outros testes saem do caminho)."""
    await painel.pool.execute("update agentesia_followups set situacao = 'cancelado' where situacao in ('pendente', 'reservado') and id_lead <> $1::uuid", id_lead)
    await painel.pool.execute("update agentesia_followups set agendado_para = now() - interval '1 minute' where situacao = 'pendente' and id_lead = $1::uuid", id_lead)


# ============================================================================ o painel e o disparador dizem o mesmo
NORMAL = (("ia", "Oi! Ficou com alguma sequela?"), ("lead", "caí da escada"), ("ia", "Entendi. Isso faz quanto tempo?"))
CASOS: dict[str, dict[str, Any]] = {
    "sai normal": {"motivo": None},
    "sai mesmo com o lead tendo pedido outro dia": {"motivo": None, "falas": (("ia", "Podemos seguir?"), ("lead", "semana que vem a gente conversa"))},
    "sai mesmo com luto (a prévia avisa)": {"motivo": None, "falas": (("ia", "Podemos seguir?"), ("lead", "minha mãe faleceu ontem"))},
    "sai na conversa de 10 dias": {"motivo": None, "ha_min": 10 * 24 * 60},
    "follow-up desligado": {"motivo": "followup_desligado", "conta": {"followup": {"ativo": False}}},
    "escritório com a IA desligada": {"motivo": "ia_desligada_no_escritorio",
                                      "sql": "update agentesia_escritorios set ia_desligada = true where id = $2::uuid and $1::uuid is not null"},
    "agente pausado": {"motivo": "agente_pausado",
                       "sql": "update agentesia_agentes set situacao = 'pausado' where id_escritorio = $2::uuid and $1::uuid is not null"},
    "modo teste": {"motivo": "modo_teste",
                   "sql": "update agentesia_agentes set modo = 'teste' where id_escritorio = $2::uuid and $1::uuid is not null"},
    "desqualificado": {"motivo": "lead_desqualificado", "lead": {"etapa": "desqualificado"}},
    "pediu para parar": {"motivo": "lead_pediu_para_parar", "falas": (("ia", "Oi!"), ("lead", "para de me mandar mensagem"))},
    "disse que foi engano e falou de novo": {"motivo": "lead_pediu_para_parar",
                                             "falas": (("ia", "Oi!"), ("lead", "foi engano"), ("ia", "Tudo bem!"), ("lead", "bom dia"))},
    "etapa de contrato assinado": {"motivo": "contrato_assinado", "lead": {"etapa": "contrato_assinado"}},
    "contrato assinado": {"motivo": "contrato_assinado", "contrato": "assinado"},
    "sem etapa": {"motivo": "etapa_sem_followup", "lead": {"etapa": None}},
    "contrato que deu erro": {"motivo": "contrato_com_a_equipe", "contrato": "erro"},
    "sem atendimento": {"motivo": "lead_sem_atendimento", "lead": {"id_sessao_helena": None}},
    "WhatsApp não entrega": {"motivo": "whatsapp_nao_entrega",
                             "sql": "update agentesia_mensagens set situacao_envio = 'falhou' where id_lead = $1::uuid and autor = 'ia' and $2::uuid is not null"},
    "mensagem pronta na fila": {"motivo": "mensagem_agendada", "sql": """
        insert into agentesia_agendador_itens (id_escritorio, id_canal_helena, tipo_canal, telefone, tipo, texto, agendada_para)
        select l.id_escritorio, 'ch', 'nao_oficial', c.telefone_normalizado, 'texto', 'Oi', now() + interval '1 day'
          from agentesia_leads l join agentesia_contatos c on c.id = l.id_contato where l.id = $1::uuid and l.id_escritorio = $2::uuid"""},
    "sem crédito": {"motivo": "sem_saldo", "sem_saldo": True},
    "nunca respondeu e já recebeu o máximo": {
        "motivo": "limite_sem_resposta", "falas": (("lead", "oi"), ("ia", "Oi! Como foi o acidente?")),
        "conta": {"followup": {"limites": {**regras.LIMITES_PADRAO, "max_toques_sem_resposta": 1}}},
        "sql": """insert into agentesia_followups (id_escritorio, id_lead, passo, base, agendado_para, situacao, enviado_em)
                  values ($2::uuid, $1::uuid, 0, now() - interval '80 minutes', now() - interval '70 minutes', 'enviado', now() - interval '70 minutes')"""},
    "escritório sem conexão": {"motivo": "escritorio_sem_conexao_whatsapp",
                               "sql": "update agentesia_integracoes set id_segredo_vault = null where id_escritorio = $2::uuid and $1::uuid is not null"},
    "número oficial depois de 24 h sem mensagem aprovada": {"motivo": "janela_fechada_sem_modelo", "ha_min": 25 * 60, "conta": {"tipo": "oficial"}},
    "não sabe ler": {"motivo": "lead_nao_sabe_ler", "falas": (("ia", "Oi!"), ("lead", "eu não sei ler"))},
    "a casa se despediu": {"motivo": "conversa_encerrada", "falas": (("lead", "obrigado"), ("ia", "Então vou encerrar o atendimento por aqui."))},
    "não teve acidente": {"motivo": "lead_sem_acidente", "falas": (("ia", "Como foi?"), ("lead", "não sofri acidente")),
                          "conta": {"config": {"catalogo": {"nome": "Auxílio-Acidente"}}}},
    "já tem advogado": {"motivo": "caso_para_conferir", "sql": """
        insert into agentesia_lead_fatos (id_escritorio, id_lead, chave, valor, fonte)
        values ($2::uuid, $1::uuid, 'tem_advogado_no_caso', to_jsonb('sim'::text), 'extrator')"""},
    "em Assinatura sem link": {"motivo": "contrato_sem_link", "lead": {"etapa": "assinatura"}},
    "quer presencial": {"motivo": "lead_quer_presencial", "falas": (("ia", "Podemos seguir?"), ("lead", "quero ir pessoalmente no escritório"))},
    "recusou na última fala": {"motivo": "lead_recusou_seguir", "falas": (("ia", "Podemos seguir?"), ("lead", "vou deixar pra lá"))},
    "o atendimento leu a recusa": {"motivo": "lead_recusou_seguir", "sql": """
        insert into agentesia_eventos (id_escritorio, id_lead, tipo, gravidade, responsavel, descricao)
        values ($2::uuid, $1::uuid, 'lead_recusou_seguir', 'info', 'lead', 'não quer')"""},
    "espera a OAB do advogado": {"motivo": "pendencia_da_casa", "falas": (("ia", "Podemos seguir?"), ("lead", "qual o número da OAB do advogado?"))},
}


@pg
@pytest.mark.parametrize("nome", list(CASOS))
async def test_o_painel_recusa_o_que_o_disparador_nao_mandaria(painel: Painel, monkeypatch, nome: str):  # noqa: F811
    from app import cobranca

    caso = CASOS[nome]
    conta = await com_whatsapp(painel, **caso.get("conta", {}))
    lead = await conversa(painel, conta, *caso.get("falas", NORMAL), ha_min=caso.get("ha_min", 90), **caso.get("lead", {}))
    if caso.get("contrato"):
        await painel.pool.execute(
            """insert into agentesia_contratos (id_escritorio, id_lead, versao, dados, dados_hash, situacao)
               values ($1::uuid, $2::uuid, 1, '{}'::jsonb, 'x', $3)""", conta["id"], lead["id"], caso["contrato"])
    if caso.get("sql"):
        await painel.pool.execute(caso["sql"], lead["id"], conta["id"])
    if caso.get("sem_saldo"):
        async def acabou(_conexao: Any, _id: Any) -> bool:
            return True
        monkeypatch.setattr(cobranca, "bloqueado", acabou)

    ctx = await servico._contexto_do_lead(painel.pool, lead["id"])
    assert ctx is not None
    config = regras.Config.de(ctx["config_agente"].get("followup"))
    previsto = await followup.por_que_nao_sai(painel.pool, ctx, config, agora())
    assert previsto == caso["motivo"]
    assert previsto is None or previsto in followup.NAO_SAI, "motivo sem texto para a tela"

    # O mesmo lead no disparador de verdade, com um toque que a equipe tivesse marcado.
    passo = await servico.passo_da_equipe(painel.pool, ctx, config, agora())
    await painel.pool.execute(
        """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para, motivo)
           values ($1::uuid, $2::uuid, $3::uuid, $4, now(), now(), $5)""", conta["id"], lead["id"], conta["agente"],
        passo if passo is not None else 1, servico.MOTIVO_DA_EQUIPE)
    await na_hora(painel, lead["id"])
    whats = WhatsApp()
    assert await whats.disparador(painel, decide=ADIA).rodar_uma_vez() == 1
    toque = [f for f in await painel.followups(lead["id"]) if f["base"] > agora() - timedelta(minutes=5)][0]
    if caso["motivo"] is None:
        assert (toque["situacao"], len(whats.textos)) == ("enviado", 1), (toque["motivo"], whats.textos)
    else:
        assert toque["situacao"] in ("cancelado", "falhou") and toque["motivo"] == caso["motivo"] and not whats.textos


def test_todo_motivo_do_disparador_tem_texto_no_painel():
    """Os motivos que o disparador grava ao cancelar, lidos do próprio código: um novo precisa entrar no painel (e na paridade)."""
    import inspect
    import re

    from app import cobranca
    codigo = inspect.getsource(servico.Disparador._processar) + inspect.getsource(servico.motivo_para_nao_mandar)
    motivos = set(re.findall(r'_fechar\(f, "(?:cancelado|falhou)", "(\w+)"', codigo)) | set(re.findall(r'^\s+return "(\w+)"', codigo, re.M))
    motivos.add(cobranca.MOTIVO)
    # Não existem na hora de marcar: ou o disparador só sabe no envio, ou a base do toque marcado é agora.
    so_no_envio = {"lead_inexistente", "cadencia_alterada", "agente_decidiu_nao_enviar", "meta_limite_por_pessoa", "lead_respondeu",
                   "equipe_falou", "toque_atrasado_demais"}
    assert motivos - so_no_envio <= set(followup.NAO_SAI), motivos - so_no_envio - set(followup.NAO_SAI)
    assert {c["motivo"] for c in CASOS.values() if c["motivo"]} == set(followup.NAO_SAI), "todo motivo do painel tem um caso na paridade"


# ============================================================================ marcar pela tela
@pg
async def test_marcar_pela_tela_troca_o_que_estava_e_sai_uma_vez(painel: Painel):  # noqa: F811
    conta = await com_whatsapp(painel)
    lead = await conversa(painel, conta, *NORMAL)
    pessoa = await painel.equipe()
    velho = agora() + timedelta(hours=1)
    await painel.pool.execute(
        """insert into agentesia_followups (id_escritorio, id_lead, id_agente, passo, base, agendado_para)
           values ($1::uuid, $2::uuid, $3::uuid, 0, now(), $4)""", conta["id"], lead["id"], conta["agente"], velho)
    dia = (agora() + timedelta(days=3)).astimezone(timezone(timedelta(hours=-3))).replace(hour=15, minute=30, second=0, microsecond=0)
    escolha = f"{dia:%Y-%m-%dT%H:%M}"
    quadro = await painel.previa(lead, "agendar_followup", quando=escolha)
    assert quadro["pode"] and quadro["confirmar"] == f"Marcar para {quando(dia)}"
    assert any(quando(velho) in t for t in quadro["acontece"]) and "a IA relê a conversa" in quadro["acontece"][0]
    r = await painel.executar(lead, "agendar_followup", quando=escolha)
    assert r.status_code == 200, r.text
    antigo, novo = await painel.followups(lead["id"])
    assert (antigo["situacao"], antigo["motivo"]) == ("cancelado", "trocado_pela_equipe")
    # Três dias depois é outro dia: entra no toque de 24 h da cadência.
    assert (novo["situacao"], novo["motivo"], novo["passo"], novo["agendado_para"]) == ("pendente", servico.MOTIVO_DA_EQUIPE, 1, dia)
    linha = (await painel.historico(lead["id"]))[-1]
    assert (linha["acao"], linha["depois"]["followup"], str(linha["id_usuario"])) == ("agendar_followup", novo["agendado_para"].isoformat(), pessoa["id"])
    assert linha["antes"]["followup"][:16] == velho.isoformat()[:16]
    assert (await painel.pedir("abrir", lead)).json()["funcoes"][4]["legenda"] == f"Sai {quando(dia)}"

    # No dia: a IA acha melhor adiar, mas quem marcou foi a equipe.
    await na_hora(painel, lead["id"])
    whats = WhatsApp()
    disparador = whats.disparador(painel, decide=ADIA)
    assert await disparador.rodar_uma_vez() == 1 and whats.textos == ["Oi! Podemos seguir com o seu caso?"]
    assert await disparador.rodar_uma_vez() == 0 and len(whats.textos) == 1


@pg
async def test_o_dia_marcado_nao_e_empurrado(painel: Painel):  # noqa: F811
    conta = await com_whatsapp(painel)
    lead = await conversa(painel, conta, *NORMAL)
    marcado = agora() + timedelta(days=5)
    r = await servico.agendar_pela_equipe(painel.pool, lead["id"], marcado)
    assert r["feito"] and r["antes"] is None

    async def do_dia() -> tuple[str, str, datetime]:
        f = (await painel.followups(lead["id"]))[-1]
        return f["situacao"], f["motivo"], f["agendado_para"]
    # O escritório muda a cadência: o toque marcado pela equipe fica onde está.
    antes = {"ativo": True, "horario": {"inicio": 0, "fim": 24, "dias": [0, 1, 2, 3, 4, 5, 6]}, "passos": [{"apos_horas": 1}, {"apos_horas": 24}]}
    depois = {**antes, "passos": [{"apos_horas": 2}, {"apos_horas": 30}]}
    await servico.reprogramar_do_agente(painel.pool, conta["agente"], antes, depois)
    assert await do_dia() == ("pendente", servico.MOTIVO_DA_EQUIPE, marcado)
    # Reagendado pelo próprio disparador (fora do expediente, WhatsApp fora do ar): continua sendo da equipe.
    disparador = WhatsApp().disparador(painel)
    f = (await painel.followups(lead["id"]))[-1]
    await disparador._reagendar(f, marcado + timedelta(hours=1), "fora_do_horario")
    assert await do_dia() == ("pendente", servico.MOTIVO_DA_EQUIPE, marcado + timedelta(hours=1))
    await painel.pool.execute("update agentesia_followups set situacao = 'reservado', tentativas = 1 where id = $1", f["id"])
    await disparador._adiar_ou_falhar({**f, "tentativas": 1}, "envio: fora_do_ar")
    assert (await do_dia())[:2] == ("pendente", servico.MOTIVO_DA_EQUIPE)
    # Reservado para sair agora: marcar outro dia não cria um segundo.
    await painel.pool.execute("update agentesia_followups set situacao = 'reservado' where id = $1", f["id"])
    assert await servico.agendar_pela_equipe(painel.pool, lead["id"], marcado) == {"feito": False, "motivo": "saindo_agora"}
    assert len(await painel.followups(lead["id"])) == 1


@pg
async def test_a_hora_que_a_tela_promete_e_a_que_sai(painel: Painel):  # noqa: F811
    """Fora do expediente do follow-up a tela já diz a hora de verdade, a mesma que fica gravada."""
    local = agora().astimezone(timezone(timedelta(hours=-3)))
    amanha = local + timedelta(days=1)
    conta = await com_whatsapp(painel, followup={"horario": {"inicio": 9, "fim": 18, "dias": [0, 1, 2, 3, 4, 5, 6]}})
    lead = await conversa(painel, conta, *NORMAL)
    await painel.equipe()
    escolha = f"{amanha:%Y-%m-%d}T22:00"
    quadro = await painel.previa(lead, "agendar_followup", quando=escolha)
    assert quadro["pode"] and "todos os dias, das 9 h às 18 h" in quadro["avisos"][0]["texto"]
    assert (await painel.executar(lead, "agendar_followup", quando=escolha)).status_code == 200
    gravado = (await painel.followups(lead["id"]))[-1]["agendado_para"]
    assert quadro["confirmar"] == f"Marcar para {quando(gravado)}"
    assert 9 <= gravado.astimezone(local.tzinfo).hour < 10 and gravado.astimezone(local.tzinfo).date() == (amanha + timedelta(days=1)).date()
    # A mensagem pronta não obedece a esse horário: a tela avisa e sai na hora pedida.
    for hora, avisa in (("22:00", True), ("10:00", False)):
        quadro = await painel.previa(lead, "agendar_followup", modo="pronta", quando=f"{amanha:%Y-%m-%d}T{hora}")
        assert quadro["pode"] and any("Fora do horário do follow-up" in a["texto"] for a in quadro["avisos"]) is avisa
        assert quadro["linhas"][0]["valor"].endswith(f"às {hora}")
    # Horário que já passou e texto que não é data: recusa clara.
    for ruim, trecho in ((f"{local - timedelta(hours=2):%Y-%m-%dT%H:%M}", "já passou"), ("amanhã", "Escolha o dia"),
                         (f"{local + timedelta(days=400):%Y-%m-%dT%H:%M}", "180 dias")):
        assert trecho in (await painel.previa(lead, "agendar_followup", quando=ruim))["impede"]
        assert (await painel.executar(lead, "agendar_followup", quando=ruim)).status_code == 400


@pg
async def test_marcar_com_a_ia_em_pausa(painel: Painel):  # noqa: F811
    """O follow-up não sai com a IA do lead desligada: a tela só aceita para depois que a pausa acaba."""
    conta = await com_whatsapp(painel)
    await painel.equipe()

    async def pode(horas: float, **campos: Any) -> tuple[bool, str]:
        lead = await conversa(painel, conta, *NORMAL, estado="pausado", **campos)
        dia = (agora() + timedelta(hours=horas)).astimezone(timezone(timedelta(hours=-3)))
        quadro = await painel.previa(lead, "agendar_followup", quando=f"{dia:%Y-%m-%dT%H:%M}")
        assert quadro["pode"] or quadro["atalho"]["funcao"] == "ativar_ia"
        r = await painel.executar(lead, "agendar_followup", quando=f"{dia:%Y-%m-%dT%H:%M}")
        assert r.status_code == (200 if quadro["pode"] else 409), r.text
        visor = (await painel.pedir("abrir", lead)).json()["lead"]
        return quadro["pode"], f"{visor['ia']} / {visor['ia_motivo']}"
    # Sem prazo: não. Com prazo: só depois dele.
    assert (await pode(48, motivo_estado="desativada_pela_equipe"))[0] is False
    assert (await pode(1, motivo_estado="humano_assumiu", pausado_ate=agora() + timedelta(hours=3)))[0] is False
    assert (await pode(5, motivo_estado="humano_assumiu", pausado_ate=agora() + timedelta(hours=3)))[0] is True
    # A pausa venceu há horas e a IA só volta quando o lead escrever: o toque morreria na hora de sair.
    aceita, visor = await pode(48, motivo_estado="humano_assumiu", pausado_ate=agora() - timedelta(hours=9))
    assert not aceita and visor.startswith("Em pausa / Um atendente") and "o prazo venceu" in visor and "volta quando o lead escrever" in visor


@pg
async def test_a_ia_ainda_vai_responder_agenda_depois(painel: Painel):  # noqa: F811
    """Com resposta da IA a caminho, a agenda nova seria trocada por ela segundos depois."""
    lead = await conversa(painel, await com_whatsapp(painel), *NORMAL)
    await painel.equipe()
    await painel.mensagem(lead, "lead", "foi em 2021", 0)
    await painel.mudar(lead["id"], responder_apos=agora() + timedelta(seconds=20))
    assert "Agende depois da resposta" in (await painel.previa(lead, "agendar_followup"))["impede"]


# ============================================================================ mensagem pronta
@pytest.fixture
async def agendador(painel: Painel):  # noqa: F811
    """O Mensagem Agendada de verdade, com a Helena simulada (a mesma do teste ponta a ponta dele)."""
    from app.agendador.banco import RepoAgendador
    from app.agendador.servico import Agendador
    from tests.test_agendador_ponta_a_ponta import HelenaSimulada

    helena = HelenaSimulada()
    http = httpx.AsyncClient(transport=httpx.MockTransport(helena))
    painel.app.state.agendador_painel = Agendador(RepoAgendador(painel.pool), helena_url="https://helena.teste",
                                                  helena_por_token=lambda t, u: HelenaConta(t, u, http=http))
    try:
        yield painel.app.state.agendador_painel, helena
    finally:
        await http.aclose()


async def na_helena(painel: Painel, helena: Any, conta: dict[str, Any], lead: dict[str, str]) -> None:  # noqa: F811
    """O atendimento do lead existe na Helena simulada."""
    canal = await painel.pool.fetchval("select id_canal_helena from agentesia_canais where id = $1::uuid", conta["canal"])
    helena.sessoes[lead["sessao"]] = {"canal": canal, "janela": "ACTIVE", "contato": "c-1", "fone": "+" + lead["telefone"], "nome": "Maria Souza"}


@pg
async def test_mensagem_pronta_sai_uma_vez_e_segura_a_ia(painel: Painel, agendador):  # noqa: F811
    from app.agendador.envio import Motor

    ag, helena = agendador
    conta = await com_whatsapp(painel)
    lead = await conversa(painel, conta, *NORMAL)
    await na_helena(painel, helena, conta, lead)
    pessoa = await painel.equipe()
    dia = (agora() + timedelta(hours=6)).astimezone(timezone(timedelta(hours=-3)))
    pedido = {"modo": "pronta", "quando": f"{dia:%Y-%m-%dT%H:%M}", "texto": "Oi Maria, amanhã às 9 h é a sua perícia."}
    quadro = await painel.previa(lead, "agendar_followup", **pedido)
    assert quadro["pode"] and "exatamente este texto" in quadro["acontece"][0]
    assert (await painel.executar(lead, "agendar_followup", **{**pedido, "texto": "  "})).status_code == 400
    r = await painel.executar(lead, "agendar_followup", **pedido)
    assert r.status_code == 200 and r.json()["titulo"] == "Mensagem agendada", r.text
    linha = (await painel.historico(lead["id"]))[-1]
    assert (linha["acao"], linha["depois"]["modo"], str(linha["id_usuario"])) == ("agendar_mensagem", "pronta", pessoa["id"])
    # O mesmo texto na mesma hora (outra pessoa, outro pop-up): não entra de novo.
    repetida = await painel.executar(lead, "agendar_followup", **pedido)
    assert repetida.status_code == 409 and "já está na fila" in repetida.json()["erro"]
    # Com ela na fila, o follow-up da IA não entra: a tela diz antes.
    assert "mensagem pronta na fila" in (await painel.previa(lead, "agendar_followup"))["impede"]
    # Na hora, sai exatamente o texto, uma vez.
    await painel.pool.execute("update agentesia_agendador_itens set agendada_para = now() - interval '1 minute' where id_escritorio = $1::uuid", conta["id"])
    motor = Motor(ag, intervalo_s=1)
    await motor.rodada()
    await motor.rodada()
    assert [m["text"] for m in helena.enviados()].count(pedido["texto"]) == 1        # a rodada é de todas as contas do banco


@pg
async def test_mensagem_pronta_so_no_atendimento_do_proprio_lead(painel: Painel, agendador):  # noqa: F811
    _, helena = agendador
    conta = await com_whatsapp(painel)
    lead, outro = await conversa(painel, conta, *NORMAL), await conversa(painel, conta, *NORMAL)
    await na_helena(painel, helena, conta, lead)
    helena.sessoes[lead["sessao"]]["fone"] = "+" + outro["telefone"]                  # o atendimento mudou de contato
    await painel.equipe()
    pedido = {"modo": "pronta", "quando": f"{(agora() + timedelta(hours=1)).astimezone(timezone(timedelta(hours=-3))):%Y-%m-%dT%H:%M}", "texto": "oi"}
    r = await painel.executar(lead, "agendar_followup", **pedido)
    assert r.status_code == 409 and "outro contato" in r.json()["erro"]
    # Atendimento que a Helena não acha: o erro real, e nada na fila nem no histórico.
    sem = await conversa(painel, conta, *NORMAL)
    r = await painel.executar(sem, "agendar_followup", **pedido)
    assert r.status_code == 409 and "Não achei este atendimento" in r.json()["erro"]
    assert not await painel.pool.fetchval("select count(*) from agentesia_agendador_itens where id_escritorio = $1::uuid", conta["id"])
    assert not await painel.historico(lead["id"]) and not await painel.historico(sem["id"])
    # Número oficial: mensagem comum só até 24 h da última fala do lead.
    oficial = await conversa(painel, await com_whatsapp(painel, tipo="oficial"), ("lead", "oi"), ha_min=23 * 60)
    tarde = {**pedido, "quando": f"{(agora() + timedelta(hours=3)).astimezone(timezone(timedelta(hours=-3))):%Y-%m-%dT%H:%M}"}
    assert "24 h" in (await painel.previa(oficial, "agendar_followup", **tarde))["impede"]
    assert (await painel.executar(oficial, "agendar_followup", **tarde)).status_code == 409


# ============================================================================ cancelar
@pg
async def test_cancelar_so_o_que_foi_escolhido(painel: Painel, agendador):  # noqa: F811
    _, helena = agendador
    conta = await com_whatsapp(painel)
    lead = await conversa(painel, conta, *NORMAL)
    await na_helena(painel, helena, conta, lead)
    await painel.equipe()
    assert not (await painel.previa(lead, "cancelar_followup"))["pode"]
    assert (await servico.agendar_pela_equipe(painel.pool, lead["id"], agora() + timedelta(days=2)))["feito"]
    pedido = {"modo": "pronta", "quando": f"{(agora() + timedelta(hours=5)).astimezone(timezone(timedelta(hours=-3))):%Y-%m-%dT%H:%M}", "texto": "Oi Maria"}
    assert (await painel.executar(lead, "agendar_followup", **pedido)).status_code == 200
    # Dois na fila: nada vem escolhido, para não cancelar o errado.
    quadro = await painel.previa(lead, "cancelar_followup")
    campo = quadro["campos"][0]
    assert campo["valor"] == "" and len(campo["opcoes"]) == 2 and "Oi Maria" in campo["opcoes"][1]["nome"]
    assert (await painel.executar(lead, "cancelar_followup")).status_code == 409
    r = await painel.executar(lead, "cancelar_followup", qual=campo["opcoes"][1]["valor"])
    assert r.status_code == 200 and r.json()["titulo"] == "Mensagem cancelada", r.text
    assert await painel.pool.fetchval("select situacao from agentesia_agendador_itens where id_escritorio = $1::uuid", conta["id"]) == "cancelada"
    assert (await painel.followups(lead["id"]))[-1]["situacao"] == "pendente"
    # O da IA, agora o único: já vem escolhido.
    quadro = await painel.previa(lead, "cancelar_followup")
    assert quadro["campos"][0]["valor"] == "ia"
    assert (await painel.executar(lead, "cancelar_followup", qual="ia")).status_code == 200
    ultimo = (await painel.followups(lead["id"]))[-1]
    assert (ultimo["situacao"], ultimo["motivo"]) == ("cancelado", "cancelado_pela_equipe")
    assert [h["acao"] for h in await painel.historico(lead["id"])] == ["agendar_mensagem", "cancelar_mensagem", "cancelar_followup"]
    # A mensagem de um lead não sai pelo pop-up de outro, da mesma conta ou de fora.
    assert (await painel.executar(lead, "agendar_followup", **pedido)).status_code == 200
    qual = (await painel.previa(lead, "cancelar_followup"))["campos"][0]["valor"]
    for alheio in (await conversa(painel, conta, *NORMAL), await conversa(painel, await com_whatsapp(painel), *NORMAL)):
        assert (await painel.executar(alheio, "cancelar_followup", qual=qual)).status_code == 409
    assert (await painel.previa(lead, "cancelar_followup"))["campos"][0]["valor"] == qual
