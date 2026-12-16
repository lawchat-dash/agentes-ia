"""A IA não atropela a equipe nem recomeça o roteiro com cliente antigo (conversas da Coelho, 09/12)."""
from __future__ import annotations

from datetime import timedelta

from app.banco.tipos import Mensagem
from app.cerebro import turno
from app.pipeline import Atendimento as Pipeline, agora


def _m(autor, texto, minutos_atras):
    return Mensagem(id="x", autor=autor, tipo="texto", texto=texto, texto_extraido=None,
                    enviada_em=agora() - timedelta(minutes=minutos_atras))


def test_equipe_que_respondeu_nas_ultimas_horas_tira_a_ia():
    hist = [_m("lead", "Olá, quero saber do auxílio", 300), _m("humano", "[O atendente enviou um áudio ao lead.]", 91)]
    assert Pipeline._equipe_atendendo(hist)


def test_saudacao_automatica_e_disparo_nao_contam():
    assert not Pipeline._equipe_atendendo([_m("lead", "Olá", 30), _m("humano", "Olá! 😊 É um prazer conversar com você!", 29)])
    assert not Pipeline._equipe_atendendo([_m("humano", "Oi! Temos novidades sobre o seu benefício", 20)])


def test_equipe_que_falou_ha_muito_tempo_nao_segura():
    assert not Pipeline._equipe_atendendo([_m("lead", "oi", 600), _m("humano", "Me manda o laudo?", 4 * 60)])


def test_equipe_que_reativa_lead_parado_depois_da_ia_nao_segura():
    # Viana CCIA-3010 (16/12): retomada da IA ontem, a equipe puxou o lead hoje e ele respondeu
    hist = [_m("lead", "Jean", 1400), _m("ia", "Qual era a sua profissão na época do acidente?", 1340),
            _m("humano", "Bom dia, vamos conversar sobre seu auxílio acidente?", 50), _m("lead", "Já consegui dar entrada", 3)]
    assert not Pipeline._equipe_atendendo(hist)
    # a equipe respondendo à última mensagem do lead continua segurando
    assert Pipeline._equipe_atendendo(hist + [_m("humano", "Que ótimo! Me conta como foi?", 2)])


def _entrada(novas, historico=(), midias=None):
    return turno.Entrada(escritorio="Coelho Advogados", agente="Laura", etapa="sdr", novas=list(novas),
                         historico=list(historico), midias_roteiro=midias or {})


def test_apresentacao_e_video_saem_quando_a_equipe_ja_falou():
    hist = [{"autor": "lead", "texto": "Olá, quero ajuda"}, {"autor": "atendente", "texto": "Qual o seu problema na coluna?"}]
    video = "https://x.supabase.co/storage/v1/object/public/m/video/abc-video-inicialvtp.mp4"
    msgs = [{"tipo": "midia", "url": video},
            {"tipo": "texto", "texto": "Olá! Me chamo Laura, do escritório Coelho Advogados."},
            {"tipo": "texto", "texto": "Em que mês e ano aconteceu o acidente?"}]
    final = turno._sem_apresentacao_depois_da_equipe(_entrada(["Não"], hist, {"video inicial": video}), msgs)
    assert final == [{"tipo": "texto", "texto": "Em que mês e ano aconteceu o acidente?"}]


def test_lead_novo_mantem_a_apresentacao():
    msgs = [{"tipo": "texto", "texto": "Olá! Me chamo Laura, do escritório Coelho Advogados."}]
    hist = [{"autor": "lead", "texto": "Olá"}, {"autor": "atendente", "texto": "Olá! 😊 É um prazer conversar com você!"}]
    assert turno._sem_apresentacao_depois_da_equipe(_entrada(["oi"], hist), msgs) == msgs


def test_cliente_antigo_pela_fala():
    for fala in ("boa tarde o número do processo eu quero", "Aquele prazo dos 5 dias do processo são corridos ou úteis?",
                 "Já está com determinação do juiz pro INSS se posicionar", "E já estava falando com vcs"):
        assert turno._cliente_antigo_pela_fala(_entrada([fala])), fala
    for fala in ("o INSS me deu prazo de 30 dias", "dei entrada no processo no INSS sozinha", "foi em 2018"):
        assert not turno._cliente_antigo_pela_fala(_entrada([fala])), fala


async def test_pausa_vencida_sem_resposta_da_equipe_a_ia_responde():
    from datetime import datetime, timezone
    from tests.test_pipeline import CANAL, LEAD, SIMPLES, montar, webhook

    atendimento, repo, helena = montar(SIMPLES)
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    enviadas = len(helena.enviadas)
    humano = webhook("Qual o problema na coluna?", de=CANAL, para=LEAD, direcao="TO_HUB", origem="DEFAULT",
                     evento="MESSAGE_SENT")
    assert (await atendimento.receber(humano))["feito"] == "pausado"
    lead = next(iter(repo.leads.values()))
    lead.pausado_ate = datetime.now(timezone.utc) - timedelta(seconds=1)      # os 15 min venceram
    await atendimento.receber(webhook("é hérnia de disco"))
    await atendimento.aguardar_esperas()
    # Dono (16/12): a pausa venceu e a equipe não respondeu a última mensagem do lead: a IA volta e responde.
    assert len(helena.enviadas) > enviadas


async def test_tá_bom_para_a_equipe_que_encerrou_nao_reativa_a_ia():
    """16/12 (noite, Coelho f17a196b): a equipe encerrou, o lead disse "Tá bom" e, vencida a pausa, a IA voltou a
    perguntar o caso. Confirmação curta à fala da equipe não é mensagem pendente."""
    from datetime import datetime, timezone
    from tests.test_pipeline import CANAL, LEAD, SIMPLES, montar, webhook

    atendimento, repo, helena = montar(SIMPLES)
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    await atendimento.receber(webhook("Como você já tem advogado, não conseguimos lhe auxiliar.", de=CANAL, para=LEAD,
                                      direcao="TO_HUB", origem="DEFAULT", evento="MESSAGE_SENT"))
    enviadas = len(helena.enviadas)
    lead = next(iter(repo.leads.values()))
    lead.pausado_ate = datetime.now(timezone.utc) - timedelta(seconds=1)
    await atendimento.receber(webhook("Tá bom 👍"))
    await atendimento.aguardar_esperas()
    assert len(helena.enviadas) == enviadas


async def test_mensagem_durante_a_pausa_e_respondida_quando_a_pausa_vence():
    """Dono (16/12, Viana CCIA-2973): o lead escreveu na pausa da equipe e ninguém respondeu: vencida a pausa, a IA
    responde a mensagem que ficou pendente (sem o lead precisar escrever de novo)."""
    from datetime import datetime, timezone
    from tests.test_pipeline import CANAL, LEAD, SIMPLES, montar, webhook

    atendimento, repo, helena = montar(SIMPLES)
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    await atendimento.receber(webhook("Vamos seguir com seu auxílio?", de=CANAL, para=LEAD, direcao="TO_HUB",
                                      origem="DEFAULT", evento="MESSAGE_SENT"))
    enviadas = len(helena.enviadas)
    await atendimento.receber(webhook("Sim, pode ser"))
    await atendimento.aguardar_esperas()
    lead = next(iter(repo.leads.values()))
    assert len(helena.enviadas) == enviadas                       # na pausa: calada
    assert await repo.responder_apos(lead.id) is not None         # e marcada para quando a pausa vence
    lead.pausado_ate = datetime.now(timezone.utc) - timedelta(seconds=1)
    await atendimento.processar(lead.id)
    assert len(helena.enviadas) > enviadas                        # pausa vencida, sem resposta da equipe: a IA responde


async def test_banco_so_leitura_nao_deixa_o_lead_sem_resposta():
    from tests.test_pipeline import SIMPLES, montar

    atendimento, repo, helena = montar(SIMPLES)

    class ReadOnlySQLTransactionError(Exception):
        pass

    agendados = []
    atendimento._agendar = lambda id_lead, espera: agendados.append((id_lead, espera))
    marcadas = []

    async def marcar(ids, id_turno):
        marcadas.append(ids)
    repo.marcar_no_turno = marcar
    from types import SimpleNamespace
    lead = SimpleNamespace(id="lead-1")
    esc = SimpleNamespace(id="esc-1")
    await atendimento._turno_quebrou(esc, lead, "turno-1", ["m1"], ReadOnlySQLTransactionError("read-only"))
    assert agendados == [("lead-1", atendimento.ESPERA_BANCO_S)] and marcadas == []   # a mensagem segue esperando


async def test_boas_vindas_automatica_nao_pausa_a_ia():
    from tests.test_pipeline import CANAL, LEAD, SIMPLES, montar, webhook

    atendimento, repo, helena = montar(SIMPLES)
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    texto = ("Olá! 😊 É um prazer conversar com você! Me conta, o que aconteceu com você? Pode me mandar um áudio "
             "explicando sua situação!")
    await atendimento.receber(webhook(texto, de=CANAL, para=LEAD, direcao="TO_HUB", origem="DEFAULT", evento="MESSAGE_SENT"))
    lead = next(iter(repo.leads.values()))
    assert lead.estado == "ativo"
    await atendimento.receber(webhook("Pode me ajudar com outra pergunta?", de=CANAL, para=LEAD, direcao="TO_HUB",
                                      origem="DEFAULT", evento="MESSAGE_SENT"))
    assert next(iter(repo.leads.values())).estado == "pausado"            # fala de verdade da equipe pausa


def test_cliente_do_escritorio_pela_fala():
    pergunta = "Esse pedido que está em análise até agora está com o nosso escritório, ou foi feito por conta própria?"
    hist = [{"autor": "você", "texto": pergunta}]
    def e(fala, h=hist, conhecimento=None):
        return turno.Entrada(escritorio="Coelho Advogados", agente="Laura", etapa="sdr", novas=[fala], historico=list(h),
                             conhecimento=conhecimento or {})
    assert turno._cliente_antigo_pela_fala(e("Acredito que esteja com vcs"))
    assert turno._cliente_antigo_pela_fala(e("eu já sou cliente de vocês", []))
    assert turno._cliente_antigo_pela_fala(e("o meu caso já está com vocês", []))
    assert not turno._cliente_antigo_pela_fala(e("fiz por conta própria"))
    dados = {"dados_escritorio": "ELISANGELA DA COSTA COELHO ROCHA SOCIEDADE INDIVIDUAL DE ADVOCACIA"}
    assert turno._cliente_antigo_pela_fala(e("deu dinheiro da doutora Elisângel, tudo certo", [], dados))
    assert not turno._cliente_antigo_pela_fala(e("a doutora Mariana do posto me atendeu", [], dados))


def test_aviso_do_whatsapp_e_audio_automatico_nao_contam_como_equipe():
    # 11/12 (lead da Coelho nunca atendido): "🕘 Aguardando mensagem" e dois áudios 1 min depois da 1ª mensagem
    aguardando = _m("humano", "🕘 _Aguardando mensagem. Essa ação pode levar alguns instantes._", 90)
    assert not Pipeline._equipe_atendendo([_m("lead", "Olá, quero ajuda", 92), aguardando])
    audio = Mensagem(id="a", autor="humano", tipo="audio", texto="[O atendente enviou um áudio ao lead.]",
                     texto_extraido=None, enviada_em=agora() - timedelta(minutes=91))
    assert not Pipeline._equipe_atendendo([_m("lead", "Olá, quero ajuda", 92), audio])
    # áudio da equipe bem depois da chegada do lead: é a equipe de verdade
    tarde = Mensagem(id="b", autor="humano", tipo="audio", texto="[O atendente enviou um áudio ao lead.]",
                     texto_extraido=None, enviada_em=agora() - timedelta(minutes=30))
    assert Pipeline._equipe_atendendo([_m("lead", "Olá, quero ajuda", 92), tarde])


async def test_copia_de_mensagem_nossa_nao_pausa_a_ia():
    # 12/12 (Coelho): o link do contrato chegou duas vezes; a cópia virou fala da equipe, pausou a IA 15 min e a pergunta
    # da lead sobre os honorários ficou sem resposta.
    from tests.test_pipeline import CANAL, LEAD, SIMPLES, montar, webhook

    atendimento, repo, helena = montar(SIMPLES)
    await atendimento.receber(webhook("oi"))
    await atendimento.aguardar_esperas()
    lead = next(iter(repo.leads.values()))
    texto = "SUA DOCUMENTAÇÃO JÁ ESTÁ PRONTA PARA ASSINATURA 📝 Assista o vídeo acima até o final antes de assinar."
    await repo.gravar_mensagem(lead=lead, autor="automacao", tipo="texto", texto=texto, texto_extraido=None,
                               url_midia=None, enviada_em=agora(), id_externo="auto-1")
    await atendimento.receber(webhook(texto, de=CANAL, para=LEAD, direcao="TO_HUB", origem="DEFAULT", evento="MESSAGE_SENT"))
    lead = next(iter(repo.leads.values()))
    assert lead.estado == "ativo"
    assert [m.autor for m in repo.mensagens[lead.id] if m.texto == texto] == ["automacao", "automacao"]
    await atendimento.receber(webhook("Oi, aqui é a Ana da equipe, vou te ajudar com o contrato.", de=CANAL, para=LEAD,
                                      direcao="TO_HUB", origem="DEFAULT", evento="MESSAGE_SENT"))
    assert next(iter(repo.leads.values())).estado == "pausado"            # fala de verdade da equipe pausa
