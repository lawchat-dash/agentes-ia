"""Limpeza da memória do n8n e datas da importação (scripts/migrar_n8n.py), sem banco."""

from datetime import datetime, timedelta, timezone

from scripts.migrar_n8n import _etapa_e_estado, distribuir_datas, normalizar_telefone, pecas_da_linha

BASE = "https://qgkllziifgiydrcpdgyl.supabase.co/storage/v1/object/public/17%20-%20Alex%20Gasparoto/"


def test_lead_sem_track_e_ferramenta_fora():
    track = "O​‌‍​Olá"
    [p] = pecas_da_linha(1, "t", {"type": "human", "content": track})
    assert p.autor == "lead" and p.texto == "OOlá" and p.id_externo == "n8n:t:1"
    assert pecas_da_linha(2, "t", {"type": "tool", "content": '[{"message":"Workflow was started"}]'}) == []
    assert pecas_da_linha(3, "t", {"type": "ai", "content": "", "tool_calls": [{"name": "qualificado"}]}) == []


def test_fala_da_equipe_vira_humano():
    [p] = pecas_da_linha(4, "t", {"type": "ai", "content": "*Nataly - Atendimento:*\nOs atrasados contam do ano passado"})
    assert p.autor == "humano"


def test_link_do_contrato_vira_automacao():
    [p] = pecas_da_linha(5, "t", {"type": "ai", "content": "SUA DOCUMENTAÇÃO Já ESTÁ PRONTA PARA ASSINATURA\n\nlink"})
    assert p.autor == "automacao"


def test_midia_separada_do_texto_e_em_ordem():
    conteudo = f"{BASE}videoinicialPTV.mp4\n\nOlá! Me chamo Nayara.\n\nEm qual ano aconteceu o acidente?"
    pecas = pecas_da_linha(6, "t", {"type": "ai", "content": conteudo})
    assert [p.tipo for p in pecas] == ["video", "texto"]
    assert pecas[0].url_midia.endswith("videoinicialPTV.mp4") and pecas[0].texto == "[vídeo enviado: videoinicialPTV]"
    assert pecas[1].texto.startswith("Olá! Me chamo Nayara.")
    assert [p.id_externo for p in pecas] == ["n8n:t:6:0", "n8n:t:6:1"]


def test_audio_com_espaco_no_nome():
    [p] = pecas_da_linha(7, "t", {"type": "ai", "content": f"{BASE}5%20Preciso%20pensar.ogg"})
    assert p.tipo == "audio" and p.texto == "[áudio enviado: 5 Preciso pensar]"


def test_datas_ancoradas_e_em_ordem():
    t0 = datetime(2026, 11, 1, 12, tzinfo=timezone.utc)
    pecas = (pecas_da_linha(1, "t", {"type": "ai", "content": "Em qual ano?"})
             + pecas_da_linha(2, "t", {"type": "human", "content": "2023"})
             + pecas_da_linha(3, "t", {"type": "ai", "content": "Qual mês?"})
             + pecas_da_linha(4, "t", {"type": "human", "content": "Janeiro"}))
    distribuir_datas(pecas, [("2023", t0 + timedelta(hours=2)), ("janeiro", t0 + timedelta(hours=5))], t0, t0 + timedelta(hours=6))
    datas = [p.enviada_em for p in pecas]
    assert datas == sorted(datas) and len(set(datas)) == 4
    assert datas[1] == t0 + timedelta(hours=2) and datas[3] == t0 + timedelta(hours=5)


def test_sem_ancora_fica_entre_inicio_e_fim():
    t0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
    pecas = pecas_da_linha(1, "t", {"type": "human", "content": "oi"}) * 1 + pecas_da_linha(2, "t", {"type": "ai", "content": "olá"})
    distribuir_datas(pecas, [], t0, t0 + timedelta(hours=3))
    assert t0 < pecas[0].enviada_em < pecas[1].enviada_em < t0 + timedelta(hours=3)


def test_etapa_e_estado():
    assert _etapa_e_estado({"agente": "contrato"}) == ("contratos", "ativo", None)
    assert _etapa_e_estado({"agente": "iadesativada", "agente_anterior": "closer"}) == ("closer", "pausado", "desativada_pela_equipe")
    assert _etapa_e_estado({"agente": "desqualificado"}) == ("desqualificado", "encerrado", "desqualificado:fim")
    assert _etapa_e_estado({"agente": "bloquearmensagem"}) == ("sdr", "encerrado", "pediu_para_parar")
    assert _etapa_e_estado({"agente": "contratoassinado"})[1:] == ("encerrado", "contrato_assinado")


def test_telefone():
    assert normalizar_telefone("551899168722") == "5518999168722"
    assert normalizar_telefone("5518991687227") == "5518991687227"


def test_gatilho_do_follow_up_do_n8n_nao_vira_fala_do_lead():
    """12/12: o fluxo de follow-up do n8n grava "Faça o Follow Up (ETAPA SDR)" como mensagem 'human' na memória
    (6.509 no Gasparotto, 7.651 no Cláudio). Não é o lead: some na importação; a fala de verdade do lead fica."""
    from scripts import migrar_n8n as m
    assert m.pecas_da_linha(1, "t", {"type": "human", "content": "Faça o Follow Up (ETAPA SDR)"}) == []
    assert m.pecas_da_linha(2, "t", {"type": "human", "content": "faca o follow-up (ETAPA CLOSER)"}) == []
    assert [p.autor for p in m.pecas_da_linha(3, "t", {"type": "human", "content": "Sim, pode fazer"})] == ["lead"]
    assert 22 in m.CLIENTES and m.CLIENTES[22]["tabela_memoria"] == "claudiomiranda"
