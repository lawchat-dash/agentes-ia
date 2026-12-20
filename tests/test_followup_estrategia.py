"""Motor de estratégia do follow-up (dono, 20/12): cada ponto de contato com uma abordagem diferente, ligada ao que o lead
falou, sem repetir e sem prometer. Falas reais resumidas; nenhum lead identificado."""
from __future__ import annotations

from dataclasses import replace
import json
from datetime import datetime, timedelta, timezone

import pytest

from app.followup import agente, estrategia, padrao, regras
from tests.test_followup_agente import COM_BANCO, base  # noqa: F401  (fixture do disparador)

AA = {"nome_agente": "Ana", "escritorio": "Souza Advocacia", "etapa": "sdr", "produto": "catalogo", "nome": None,
      "instrucao_etapa": "Pergunte a data do acidente.", "config_agente": {"catalogo": {"slug": "auxilio-acidente-v2"}},
      "config_escritorio": {}, "fatos_ditos": {}}
BPC = {**AA, "config_agente": {"catalogo": {"slug": "bpc-loas-autismo-v2"}}}
CONVERSA = [{"autor": "lead", "texto": "Olá! Quero saber sobre o auxílio-acidente"},
            {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"},
            {"autor": "lead", "texto": "machuquei o punho na obra e não consigo mais levantar peso"},
            {"autor": "ia", "texto": "Você recebeu auxílio-doença na época?"}]
SO_O_ANUNCIO = [{"autor": "lead", "texto": "Olá! Quero saber mais, por favor"}, {"autor": "ia", "texto": "Em que mês e ano aconteceu o acidente?"}]


def cfg(*horas):
    return regras.Config.de({"passos": [{"apos_horas": h} for h in horas]})


def plano(lead, horas, conversa, **extra):
    c = cfg(*horas)
    return agente.planejar(lead, c, len(horas) - 1, len(horas), conversa, **extra)


# ------------------------------------------------------------------ o ponto de contato é o tempo, não o número do toque
def test_o_ponto_de_contato_sai_do_tempo_que_o_escritorio_configurou():
    assert [estrategia.momento(h) for h in (0.5, 1, 3, 6, 20, 22, 24, 72, 168, 360, 720)] == [
        "primeiro", "primeiro", "mesmo_dia", "mesmo_dia", "um_dia", "um_dia", "um_dia", "tres_dias", "uma_semana", "longo", "longo"]
    # O 2º toque de uma cadência é "6 h"; o de outra, "24 h": cada um com a sua abordagem.
    assert plano(AA, (1, 6), CONVERSA, usadas=["pergunta_com_motivo"]).opcoes[0] == "facilitar"
    assert plano(AA, (1, 24), CONVERSA, usadas=["pergunta_com_motivo"]).opcoes[0] == "urgencia"
    assert plano(AA, (1, 24, 72), CONVERSA, usadas=["pergunta_com_motivo", "urgencia"]).opcoes[0] == "ganho"


def test_nenhuma_abordagem_volta_no_mesmo_silencio():
    for lead in (AA, BPC):
        for etapa in ("sdr", "closer", "contratos", "assinatura"):
            usadas: list[str] = []
            for horas in (1, 5, 22, 72, 168, 360, 720):                      # a cadência mais longa em produção
                conversa = CONVERSA if lead is AA else [{"autor": "lead", "texto": "meu filho tem autismo e não dorme direito"}]
                opcoes = plano({**lead, "etapa": etapa}, (horas,), conversa, usadas=usadas).opcoes
                assert opcoes and opcoes[0] not in usadas, (etapa, horas, usadas)
                usadas.append(opcoes[0])


def test_so_entra_no_menu_o_que_vale_para_o_caso():
    assert "dor" not in plano(AA, (72,), SO_O_ANUNCIO).opcoes                    # não contou nada: não dá para partir da dor
    assert "dor" in plano(AA, (72,), CONVERSA).opcoes
    for horas in (1, 6, 24, 72, 168, 720):
        assert "custo_zero" not in plano(AA, (horas,), CONVERSA).opcoes        # honorários só do Closer em diante
    # Perguntou do auxílio-acidente num agente do BPC: nenhum fato do BPC entra.
    outro = agente.planejar(BPC, cfg(72), 0, 1, CONVERSA)
    assert outro.familia == "previdenciario" and not {"ganho", "urgencia", "mito"} & set(outro.opcoes)


# ------------------------------------------------------------------ só o que é verdade para este lead
def test_a_urgencia_do_auxilio_acidente_depende_do_auxilio_doenca():
    def urgencia(fatos):
        return " ".join(estrategia.fatos_permitidos("auxilio_acidente", "urgencia", fatos, "sdr"))
    assert "dia do pedido" in urgencia({"auxilio_doenca": "nao"}) and "5 anos" not in urgencia({"auxilio_doenca": "nao"})
    assert "5 anos" in urgencia({"auxilio_doenca": "sim", "acidente_ano": "2015"})
    # Recebeu auxílio-doença há pouco: nada se perde ainda, então não há urgência para dizer (e ela sai do menu).
    recente = {"auxilio_doenca": "sim", "acidente_ano": str(datetime.now().year - 1)}
    assert urgencia(recente) == "" and "urgencia" not in plano({**AA, "fatos_ditos": recente}, (24,), CONVERSA).opcoes
    assert urgencia({}).startswith("Dependendo do caso")
    assert "atrasados" not in " ".join(estrategia.fatos_permitidos("auxilio_acidente", "ganho", {}, "sdr"))


def test_nenhum_fato_promete_nem_tem_termo_proibido():
    for familia, grupos in estrategia.FATOS.items():
        for grupo in grupos.values():
            for texto, _ in grupo:
                assert regras.termo_proibido(texto) is None, texto
                assert not agente._PROMESSA.search(agente._normal(texto)), texto


def test_a_mensagem_pronta_passa_nas_travas_da_ia():
    for familia in ("auxilio_acidente", "bpc_infantil", "bpc_idoso", "salario_maternidade", "pedido_em_analise", "reativacao_bpc"):
        for etapa in ("sdr", "closer", "contratos", "assinatura"):
            toque = agente.Toque(passo=1, total=4, horas=24, etapa=etapa, familia=familia, nome="Ana")
            for codigo in estrategia.ABORDAGENS:
                texto = estrategia.reserva(codigo, familia=familia, fatos={}, etapa=etapa, nome="Ana")
                if texto is None:
                    assert codigo in ("ganho", "urgencia", "mito", "responder_duvida", "custo_zero", "videochamada")
                    continue
                if etapa in ("contratos", "assinatura") and codigo == "urgencia":
                    assert "O escritório só consegue" in texto
                toque.atual = codigo
                assert agente.problema_da_mensagem([texto], CONVERSA, texto, toque) is None or (
                    etapa != "assinatura" and codigo in ("ajuda_tecnica", "passo_a_passo")), (familia, etapa, codigo, texto)
                assert estrategia.reserva(codigo, familia=familia, fatos={}, etapa=etapa, nome="Ana", enviados=[texto]) != texto


# ------------------------------------------------------------------ quem escolhe
def test_sem_sinal_na_conversa_vale_o_plano_do_ponto_de_contato():
    opcoes = ["urgencia", "dor", "mito"]
    assert estrategia.escolher("mito", "so_clicou", opcoes) == "urgencia"
    assert estrategia.escolher("dor", "emocional", opcoes) == "dor"
    assert estrategia.escolher("confianca", "acha_que_nao_serve", opcoes) == "mito"      # fora do menu: pelo motivo
    assert estrategia.escolher(None, None, opcoes) == "urgencia"


def test_citacao_tem_de_ser_do_lead_e_nao_se_repete():
    fala = "não consigo mais levantar peso"
    assert agente.citacao_do_lead(fala, CONVERSA) == fala
    assert agente.citacao_do_lead("meu filho tem autismo", CONVERSA) == ""
    assert agente.citacao_do_lead(fala, CONVERSA, ["Você me disse que não consegue mais levantar peso."]) == ""


# ------------------------------------------------------------------ as travas da mensagem
@pytest.mark.parametrize("texto, trecho", [
    ("Oi! Para eu continuar a análise do seu caso, me conta o ano do acidente?", "genérica"),
    ("Oi! Sigo aqui para continuar o seu atendimento, pode ser?", "genérica"),
    ("Você ainda quer ajuda com o seu caso?", "genérica"),
    ("Você tem direito ao benefício e não pode deixar passar. Vamos seguir?", "promete"),
    ("Essa é a última chance de pedir. Vamos?", "promete"),
    ("Posso gravar um áudio explicando tudo. Quer?", "não faz"),
    ("Esta é minha última mensagem. Quer seguir?", "despede"),
    ("O punho ainda dói? E o trabalho, como ficou?", "mais de uma pergunta"),
    ("O punho machucado pode contar no pedido.", "não termina com uma pergunta"),
])
def test_travas_da_mensagem(texto, trecho):
    toque = agente.planejar(AA, cfg(1, 24), 1, 2, CONVERSA, enviados=["Oi! Me conta do auxílio-doença?"])
    assert trecho in (agente.problema_da_mensagem([texto], CONVERSA, "", toque) or "")


def test_mensagem_boa_passa_e_a_repetida_nao():
    boa = ("Quem machuca o punho na obra e volta a trabalhar costuma achar que perdeu a chance.\n\n*Não precisa estar parado* para "
           "o caso ser analisado.\n\nQuer que eu te explique como funciona?")
    toque = agente.planejar(AA, cfg(1, 24), 1, 2, CONVERSA)
    assert agente.problema_da_mensagem([boa], CONVERSA, boa, toque) is None
    assert "parecida" in agente.problema_da_mensagem([boa], CONVERSA, boa, agente.planejar(AA, cfg(1, 24), 1, 2, CONVERSA, enviados=[boa]))


def test_a_mensagem_sai_em_blocos_com_a_pergunta_sozinha_no_fim():
    (t,) = agente.arrumar(["Oi, Ana! O punho ainda dói quando você levanta peso. Isso pode contar no pedido, mesmo trabalhando. "
                           "Quer que eu te explique como funciona?"])
    assert t.split("\n\n")[-1] == "Quer que eu te explique como funciona?" and t.count("\n\n") >= 1
    assert agente.arrumar(["Quem responde é o Dr. Fernando mesmo. Podemos seguir?"]) == ["Quem responde é o Dr. Fernando mesmo.\n\nPodemos seguir?"]
    assert agente.arrumar([]) == []


def test_do_2o_toque_em_diante_a_pergunta_parada_deixa_de_ser_o_assunto():
    primeiro = agente.planejar(AA, cfg(1, 24), 0, 2, CONVERSA)
    assert "PERGUNTA PENDENTE" in agente.ponto_da_retomada(CONVERSA, "sdr", primeiro)
    segundo = agente.planejar(AA, cfg(1, 24), 1, 2, CONVERSA, enviados=["Oi! Você recebeu auxílio-doença?"])
    ponto = agente.ponto_da_retomada(CONVERSA, "sdr", segundo)
    assert "PERGUNTA PARADA" in ponto and "o assunto desta mensagem é a ABORDAGEM" in ponto


def test_o_escritor_recebe_a_abordagem_os_fatos_e_o_que_ja_foi():
    toque = agente.planejar(AA, cfg(1, 24, 72), 2, 3, CONVERSA, enviados=["Toque um", "Toque dois"], usadas=["pergunta_com_motivo", "urgencia"])
    d = agente.Decisao(abordagem="ganho", citacao="não consigo mais levantar peso", decidiu=True)
    s = agente.sistema_do_agente_do_lead(AA, cfg(1, 24, 72), 2, 3, "", CONVERSA, toque, d)
    assert "ABORDAGEM DESTE TOQUE: o que muda com o benefício" in s and "todo mês, até a aposentadoria" in s
    assert "1. Toque um" in s and "2. Toque dois" in s and "não consigo mais levantar peso" in s


def test_ultima_mensagem_livre_do_numero_oficial():
    oficial = {**AA, "tipo_canal": "oficial"}
    assert agente.planejar(oficial, cfg(1, 22, 72), 1, 3, CONVERSA).ultima_da_janela
    assert not agente.planejar(oficial, cfg(1, 22, 72), 0, 3, CONVERSA).ultima_da_janela
    assert not agente.planejar(AA, cfg(1, 22, 72), 1, 3, CONVERSA).ultima_da_janela


def test_tempo_calado():
    brasilia = timezone(timedelta(hours=-3))
    agora = datetime(2026, 12, 19, 17, 0, tzinfo=brasilia)
    assert agente.tempo_calado(datetime(2026, 12, 18, 22, 0, tzinfo=timezone.utc), agora) == "há 22 horas (sexta, 18/12 às 19h00)"
    assert agente.tempo_calado(None, agora) == ""


# ------------------------------------------------------------------ o prompt do BPC não some mais
def test_prompt_que_proibe_prometer_nao_e_descartado():
    """Elson, Karina, Frederico e Fernando rodavam o BPC sem o prompt de follow-up: "nunca garanta" tinha "garanti"."""
    prompt = "Retome com carinho.\n- Nunca diga que está garantido.\n- Não cite R$ 1.621."
    c = padrao.config_do_produto({"padrao_followup": {"agentes": {"sdr": {"prompt": prompt}}}}, ativo=True)
    assert c["por_etapa"]["sdr"] == prompt
    assert regras.termo_proibido_no_prompt("Diga que o dinheiro é garantido") == "garanti"
    with pytest.raises(ValueError):
        regras.validar({"por_etapa": {"sdr": "Diga que o benefício é garantido."}})
    assert len(regras.validar({"por_etapa": {"sdr": "a" * 2900}})["por_etapa"]["sdr"]) == 2900       # não corta em 1.500


def test_prompts_de_todos_os_produtos():
    from app.followup import prompts_por_produto as pp

    assert set(estrategia.FATOS) - {"previdenciario"} == set(pp.PROMPTS)
    for familia, etapas in pp.PROMPTS.items():
        assert set(etapas) == {"sdr", "closer", "contrato", "assinatura"}
        for etapa, texto in etapas.items():
            assert 600 < len(texto) <= regras.MAX_PROMPT_DA_ETAPA, (familia, etapa, len(texto))
            assert regras.termo_proibido_no_prompt(texto) is None and "{" not in texto, (familia, etapa)
        assert set(pp.por_etapa(familia)) == {"sdr", "periododegraca", "closer", "contratos", "assinatura"}


def test_os_exemplos_de_tom_seguem_as_regras_e_nao_podem_ser_copiados():
    assert set(estrategia.EXEMPLOS) == set(estrategia.ABORDAGENS)
    for codigo, par in estrategia.EXEMPLOS.items():
        assert set(par) == {"aa", "bpc"}
        for texto in par.values():
            assert agente.forma_errada(texto) is None and agente.arrumar([texto])[0].count("?") == 1, (codigo, texto)
    copia = estrategia.exemplo("ganho", "bpc_idoso")
    assert "junto com o salário" in copia                                        # o BPC vê o do auxílio-acidente
    assert "copia o exemplo" in agente.problema_da_mensagem([copia], CONVERSA, copia, agente.planejar({**AA, "etapa": "closer"}, cfg(1, 6), 1, 2, CONVERSA))


# ------------------------------------------------------------------ prazos que o lead deu (auditoria de 20/12)
def _falou(texto, quando, *depois):
    return [{"autor": "ia", "texto": "Podemos seguir?", "quando": quando - timedelta(minutes=5)}, {"autor": "lead", "texto": texto, "quando": quando},
            *[{"autor": "ia", "texto": t, "quando": quando + timedelta(minutes=1)} for t in depois]]


def test_amanha_conta_da_hora_em_que_o_lead_falou():
    brasilia = timezone(timedelta(hours=-3))
    noite = datetime(2026, 12, 14, 23, 5, tzinfo=brasilia)
    h = _falou("amanhã a partir das 11:40 eu falo com você", noite)
    ate, _ = agente.esperar_ate(h, noite, noite + timedelta(hours=1))
    assert (ate.day, ate.hour, ate.minute) == (15, 11, 40)                        # ia para o dia 16
    assert agente.esperar_ate(h, noite, datetime(2026, 12, 15, 11, 45, tzinfo=brasilia)) is None      # venceu: sai agora
    # Cirurgia marcada: espera uma vez; depois da data, não adia de novo (adiava para o ano seguinte).
    h = _falou("minha cirurgia é dia 21 de dezembro, deixa eu me recuperar", noite)
    ate, _ = agente.esperar_ate(h, noite, noite + timedelta(hours=1))
    assert (ate.year, ate.month, ate.day) == (2027, 1, 4)
    assert agente.esperar_ate(h, noite, ate + timedelta(hours=1)) is None


def test_a_ia_combinou_de_esperar():
    brasilia = timezone(timedelta(hours=-3))
    tarde = datetime(2026, 12, 15, 15, 0, tzinfo=brasilia)
    h = _falou("vou ler com a minha esposa", tarde, "Combinado! Fico no aguardo.")
    ate, motivo = agente.esperar_ate(h, tarde, tarde + timedelta(hours=1))
    assert (ate.day, ate.hour) == (16, 9) and "combinou" in motivo
    assert agente.esperar_ate(_falou("ok", tarde, "Posso seguir?"), tarde, tarde + timedelta(hours=1)) is None


def test_ok_depois_da_recusa_nao_apaga_a_recusa():
    h = _falou("Nao e mais preciso", datetime.now(timezone.utc)) + [{"autor": "lead", "texto": "Obrigado"}, {"autor": "lead", "texto": "Ok"}]
    assert agente.recusa_na_fala(agente.fala_que_vale(h)[0])
    assert agente.recusa_na_fala("Já fechei com outro") and agente.espera_na_fala("é muita pergunta, não tenho tempo") == 72.0
    assert agente.espera_na_fala("esse valor não dá pra mim") == 72.0


def test_nao_foi_acidente_de_trabalho_nao_mata_o_lead():
    def diz(t):
        return agente.disse_que_nao_teve_acidente([{"autor": "lead", "texto": t}])
    assert diz("eu não tive acidente, é um câncer") and not diz("tenho problema na clavícula, não foi acidente de trabalho")
    assert not diz("não tive acidente, é bursite de carregar peso")


# ------------------------------------------------------------------ o motivo do silêncio manda, mesmo fora do menu
def test_quem_achou_caro_ou_perguntou_recebe_a_resposta():
    closer = agente.planejar({**AA, "etapa": "closer"}, cfg(1), 0, 1, CONVERSA)
    assert estrategia.escolher("custo_zero", "preco", closer.opcoes, closer.cabem) == "custo_zero"
    pergunta = CONVERSA + [{"autor": "lead", "texto": "onde fica o escritório de vocês?"}]
    sdr = agente.planejar(AA, cfg(1, 24), 1, 2, pergunta, usadas=["pergunta_com_motivo"])
    assert estrategia.escolher("urgencia", "duvida_sem_resposta", ["urgencia", "dor"], sdr.cabem) in ("urgencia", "responder_duvida")
    s = agente.sistema_do_agente_do_lead(AA, cfg(1, 24), 1, 2, "", pergunta, sdr, agente.Decisao(abordagem="responder_duvida"))
    assert "RESPOSTA QUE VOCÊ PODE DAR" in s and "qualquer cidade" in s


def test_convite_ja_aceito_pedido_sem_interrogacao_e_audio_perdido():
    aceito = [{"autor": "ia", "texto": "Posso começar a sua ficha?"}, {"autor": "lead", "texto": "sim"}, {"autor": "ia", "texto": "Posso começar a sua ficha?"}]
    assert agente.convite_ja_aceito(aceito) and not agente.convite_ja_aceito(aceito[:2])
    assert "JÁ DISSE SIM" in agente.ponto_da_retomada(aceito, "closer")
    assert "nome completo" in agente.pergunta_pendente([{"autor": "lead", "texto": "sim"}, {"autor": "ia", "texto": "Excelente! Me informe seu nome completo."}])
    surdo = [{"autor": "ia", "texto": "Como foi?"}, {"autor": "lead", "texto": "Não foi possível transcrever este áudio"}]
    assert agente.audio_perdido(surdo) and not agente.contou_do_caso(surdo)


def test_motivo_do_silencio_precisa_de_prova():
    mandou = [{"autor": "lead", "texto": "meu cpf é esse aqui"}, {"autor": "ia", "texto": "E o seu CEP?"}]
    assert agente.motivo_provado("desconfianca", mandou) == "sem_sinal"
    assert agente.motivo_provado("desconfianca", [{"autor": "lead", "texto": "isso é golpe?"}]) == "desconfianca"
    # No toque de 24 h a urgência só cede ao que impede a resposta.
    assert estrategia.escolher("dor", "emocional", ["urgencia", "dor"], [], "um_dia") == "urgencia"
    assert estrategia.escolher("confianca", "desconfianca", ["urgencia", "dor"], ["confianca"], "um_dia") == "confianca"


def test_abordagem_escolhida_pelo_escritorio_vem_primeiro():
    c = regras.Config.de(regras.validar({"passos": [{"apos_horas": 24, "abordagem": "ganho"}]}))
    toque = agente.planejar(AA, c, 0, 1, CONVERSA)
    assert toque.opcoes[0] == "ganho" and agente.abordagem_do_toque(agente.Decisao(abordagem="dor", silencio="emocional"), toque, CONVERSA) == "ganho"
    with pytest.raises(ValueError):
        regras.validar({"passos": [{"apos_horas": 24, "abordagem": "inventada"}]})


def test_retoques_e_emoji():
    toque = agente.planejar(AA, cfg(1, 24), 1, 2, CONVERSA, enviados=["O ano ajuda. Quer que eu te explique como funciona?"])
    assert "quer que eu explique" in agente.retoque(["O valor é todo mês.\n\nPosso te explicar?"], toque)
    assert "cartório" in agente.retoque(["A formalização é simples.\n\nVamos agora?"], toque)
    assert "presume" in agente.retoque(["Entendo seu receio.\n\nVamos agora?"], toque)
    (t,) = agente.com_emoji(["O valor entra todo mês.\n\nVamos ver isso hoje?"], "ganho", [])
    assert "✅" in t and t.endswith("?")
    assert agente.com_emoji(["A dor no punho conta.\n\nVamos?"], "ganho", []) == ["A dor no punho conta.\n\nVamos?"]
    assert agente.arrumar(["É rápido. Posso seguir? Pode responder só sim ou não."])[0].endswith("Posso seguir?")


@pytest.mark.parametrize("texto", ["Quer que eu mande o CNPJ do escritório?", "Aqui é o Dr. Fernando. Vamos seguir?", "Prefere receber por texto ou áudio?",
                                   "Quer falar com a equipe antes?", "Seguimos agora ou deixamos para outro momento?"])
def test_mais_travas_da_revisao(texto):
    assert agente.problema_da_mensagem([texto], CONVERSA, "", agente.planejar(AA, cfg(1, 24), 1, 2, CONVERSA))


# ------------------------------------------------------------------ com banco
@COM_BANCO
async def test_semana_que_vem_sai_no_dia_e_nao_e_cancelado(base):  # noqa: F811
    """SDR que pedia mais de 4 dias era adiado e, na data, cancelado como "toque_atrasado_demais"."""
    from app.modelo import ModeloFalso
    pool, montar, disparador, enviadas, linhas = base
    d = await montar()
    await pool.execute("update agentesia_mensagens set texto = 'semana que vem a gente conversa' where id_lead = $1 and autor = 'lead'", d["lead"])
    fu = disparador(ModeloFalso({"followup": {"mensagem": "Ana, o acidente deixou alguma sequela?", "outra_versao": ""}}))
    await fu.rodar_uma_vez()
    (linha,) = await linhas(d)
    assert linha["motivo"] == "lead_pediu_para_esperar" and linha["agendado_para"] > datetime.now(timezone.utc) + timedelta(days=5)
    # Passam os dias: tudo fica 7 dias mais velho.
    for tabela, campo in (("mensagens", "enviada_em"), ("followups", "base"), ("followups", "agendado_para")):
        await pool.execute(f"update agentesia_{tabela} set {campo} = {campo} - interval '7 days 2 hours' where id_lead = $1", d["lead"])
    await pool.execute("update agentesia_leads set ultima_mensagem_lead_em = ultima_mensagem_lead_em - interval '7 days 2 hours' where id = $1", d["lead"])
    antes = len(enviadas)
    await fu.rodar_uma_vez()
    assert len(enviadas) == antes + 1
    # O toque seguinte conta a partir deste, e não morre como atrasado.
    seguinte = await pool.fetchrow("select base, passo from agentesia_followups where id_lead = $1 and situacao = 'pendente'", d["lead"])
    assert seguinte is None or seguinte["base"] > datetime.now(timezone.utc) - timedelta(days=2)


@COM_BANCO
async def test_assinatura_sem_link_nao_cobra(base):  # noqa: F811
    from app.modelo import ModeloFalso
    pool, montar, disparador, enviadas, linhas = base
    d = await montar()
    etapa = await pool.fetchval("""insert into agentesia_agente_etapas (id_agente, codigo, ordem, tipo) values ($1, 'assinatura', 3, 'conversa') returning id""", d["agente"])
    await pool.execute("update agentesia_leads set id_etapa = $2 where id = $1", d["lead"], etapa)
    antes = len(enviadas)
    await disparador(ModeloFalso({})).rodar_uma_vez()
    assert len(enviadas) == antes and (await linhas(d))[-1]["motivo"] in ("contrato_sem_link", "etapa_sem_followup")


async def _de_novo(pool, d):
    await pool.execute("update agentesia_followups set agendado_para = now() - interval '1 minute' where id_lead = $1 and situacao = 'pendente'", d["lead"])
    await pool.execute("update agentesia_mensagens set enviada_em = now() - interval '2 hours' where id_lead = $1 and autor = 'ia'", d["lead"])


BOA = "O trabalho com peso piora a dor?\n\n"


@COM_BANCO
async def test_guarda_a_estrategia_e_o_2o_toque_nao_repete(base):  # noqa: F811
    from app.modelo import ModeloFalso
    pool, montar, disparador, enviadas, linhas = base
    d = await montar()
    await pool.execute("update agentesia_mensagens set texto = 'machuquei o punho na obra' where id_lead = $1 and autor = 'lead'", d["lead"])
    enviar = {"citacao": "machuquei o punho na obra", "silencio": "sem_sinal", "funcao": "enviar_followup", "horas": None,
              "motivo": "", "abordagem": "ganho", "orientacao": ""}
    modelo = ModeloFalso({"followup_decisor": [dict(enviar), dict(enviar)], "followup": [
        {"mensagem": "Ana, o punho machucado na obra deixou alguma sequela?", "outra_versao": ""},
        {"mensagem": "Dependendo do caso, o valor só começa a contar a partir do dia do pedido.\n\nQuer que eu explique como funciona?", "outra_versao": ""}]})
    fu = disparador(modelo)
    await fu.rodar_uma_vez()
    await _de_novo(pool, d)
    await fu.rodar_uma_vez()
    guardadas = [json.loads(r["detalhe"]) if isinstance(r["detalhe"], str) else r["detalhe"] for r in await pool.fetch(
        "select detalhe from agentesia_eventos where id_lead = $1 and tipo = 'followup_estrategia' order by criado_em", d["lead"])]
    assert [(g["toque"], g["momento"], g["abordagem"]) for g in guardadas] == [(1, "primeiro", "pergunta_com_motivo"), (2, "um_dia", "urgencia")]
    segundo = [p for p in modelo.pedidos if p["papel"] == "followup"][1]["sistema"]
    assert "RETOMADAS JÁ ENVIADAS" in segundo and "o punho machucado na obra deixou" in segundo
    assert "dia do pedido" in enviadas[-1]["text"]


@COM_BANCO
async def test_versao_ruim_e_reescrita_e_a_2a_ruim_vira_a_pronta(base):  # noqa: F811
    from app.modelo import ModeloFalso
    pool, montar, disparador, enviadas, linhas = base
    ruim = {"mensagem": "Oi! Sigo aqui para continuar a análise do seu caso, pode ser?", "outra_versao": "Você ainda quer ajuda?"}
    await montar()
    modelo = ModeloFalso({"followup": [dict(ruim), {"mensagem": "Ana, ficou alguma sequela do acidente, mesmo leve?", "outra_versao": ""}]})
    await disparador(modelo).rodar_uma_vez()
    assert enviadas[-1]["text"] == "Ana, ficou alguma sequela do acidente, mesmo leve?"
    assert "foram recusadas" in [p for p in modelo.pedidos if p["papel"] == "followup"][1]["conteudo"]
    await montar()
    await disparador(ModeloFalso({"followup": [dict(ruim), dict(ruim)]})).rodar_uma_vez()
    assert "Sigo aqui" not in enviadas[-1]["text"] and "Ficou com alguma sequela?" in enviadas[-1]["text"]


@COM_BANCO
async def test_ia_fora_do_ar_espera_em_vez_de_mandar_texto_de_robo(base):  # noqa: F811
    """18/12: a IA ficou sem crédito e 166 leads receberam "Sigo aqui para continuar o seu atendimento"."""
    from app.modelo import ModeloFalso
    pool, montar, disparador, enviadas, linhas = base
    d = await montar()
    antes = len(enviadas)
    for vez in range(2):
        await disparador(ModeloFalso({})).rodar_uma_vez()
        (linha,) = await linhas(d)
        assert len(enviadas) == antes and linha["situacao"] == "pendente" and linha["motivo"].startswith("ia_indisponivel"), vez
        assert timedelta(minutes=15) < linha["agendado_para"] - datetime.now(timezone.utc) < timedelta(minutes=65)
        await pool.execute("update agentesia_followups set agendado_para = now() - interval '1 minute' where id_lead = $1", d["lead"])
    await disparador(ModeloFalso({})).rodar_uma_vez()                         # 3ª vez: vai a mensagem pronta do toque
    assert len(enviadas) == antes + 1 and "Ficou com alguma sequela?" in enviadas[-1]["text"]


def test_abordagem_marcada_para_depois_fica_guardada_para_aquele_toque():
    """20/12: com o ganho marcado na 4ª tentativa, a automática da 3ª (que seria o ganho) usa outra e a escolha vale na 4ª."""
    c = cfg(1, 24, 72, 168)
    c = replace(c, passos=[*c.passos[:3], replace(c.passos[3], abordagem="ganho")])
    usadas = ["pergunta_com_motivo", "urgencia"]
    terceiro = agente.planejar(AA, c, 2, 4, CONVERSA, usadas=usadas)
    assert "ganho" not in terceiro.opcoes and terceiro.opcoes
    quarto = agente.planejar(AA, c, 3, 4, CONVERSA, usadas=[*usadas, terceiro.opcoes[0]])
    assert quarto.opcoes[0] == "ganho"


# ------------------------------------------------------------------ dono, 20/12: contrato que não existe, preço e videochamada
HONORARIOS = [*CONVERSA, {"autor": "lead", "texto": "Faz sentido sim, mas qual a porcentagem que eu pago?"},
              {"autor": "ia", "texto": "Você só paga se for aprovado: 4 parcelas do benefício e 30% dos atrasados. Os honorários ficaram claros?"}]
CLOSER = {**AA, "etapa": "closer"}


def test_quem_parou_nos_honorarios_ouve_do_preco_primeiro():
    assert agente.parou_nos_honorarios(HONORARIOS, "closer") and not agente.parou_nos_honorarios(CONVERSA, "closer")
    assert not agente.parou_nos_honorarios(HONORARIOS, "contratos")
    toque = agente.planejar(CLOSER, cfg(1, 24, 72), 1, 3, HONORARIOS, usadas=["pergunta_com_motivo"])
    assert agente.abordagem_do_toque(agente.Decisao(abordagem="ganho", silencio="preco"), toque, HONORARIOS) == "custo_zero"
    terceiro = agente.planejar(CLOSER, cfg(1, 24, 72), 2, 3, HONORARIOS, usadas=["pergunta_com_motivo", "custo_zero"])
    assert terceiro.opcoes[0] == "ganho"


@pytest.mark.parametrize("etapa,texto,pode", [
    ("closer", "Você pode conferir com calma no contrato como ficam os pagamentos.\n\nQuer ver?", False),
    ("closer", "Os honorários só são pagos se for aprovado, conforme fica no contrato.\n\nVamos começar?", False),
    ("closer", "Você não tira nada do bolso agora.\n\nFoi o valor que deixou dúvida?", True),
    ("contratos", "O contrato já está pronto para você.\n\nQuer ver?", False),
    ("contratos", "O endereço é para preencher o contrato.\n\nQual é a sua rua?", True),
    ("assinatura", "Alguma parte do contrato deixou dúvida?", True)])
def test_contrato_que_ainda_nao_existe_nao_entra_na_mensagem(etapa, texto, pode):
    problema = agente.problema_da_mensagem([texto], HONORARIOS, texto, agente.Toque(passo=1, total=4, horas=24, etapa=etapa,
                                                                                  familia="auxilio_acidente"))
    assert ("ainda não existe" not in (problema or "")) is pode


def test_videochamada_so_do_closer_em_diante_e_uma_vez():
    def opcoes(etapa, conversa, horas=168, **extra):
        return agente.planejar({**AA, "etapa": etapa}, cfg(1, horas), 1, 2, conversa, **extra)
    assert "videochamada" not in [*opcoes("sdr", HONORARIOS).opcoes, *opcoes("sdr", HONORARIOS).cabem]
    for etapa in ("contratos", "assinatura"):
        assert opcoes(etapa, HONORARIOS).opcoes[0] == "videochamada"
    ja = [*HONORARIOS, {"autor": "ia", "texto": "Quer uma videochamada com a equipe?"}]
    assert "videochamada" not in [*opcoes("contratos", ja).opcoes, *opcoes("contratos", ja).cabem]
    medo = [*HONORARIOS, {"autor": "lead", "texto": "tenho medo de golpe"}, {"autor": "ia", "texto": "Entendo. Podemos seguir?"}]
    assert opcoes("closer", medo, 24).opcoes[0] == "videochamada"


def test_so_o_toque_da_videochamada_pode_oferecer_e_sem_marcar_hora():
    boa = "Dá para fazer uma videochamada com a nossa equipe, se você quiser.\n\nQuer que eu peça para marcarem?"
    hora = "Dá para fazer uma videochamada amanhã com a nossa equipe.\n\nQuer que eu peça para marcarem?"
    toque = agente.Toque(passo=3, total=4, horas=168, etapa="closer", familia="auxilio_acidente", atual="videochamada")
    assert agente.problema_da_mensagem([boa], HONORARIOS, boa, toque) is None
    assert "a equipe combina" in agente.problema_da_mensagem([hora], HONORARIOS, hora, toque)
    toque.atual = "confianca"
    assert "oferece o que" in agente.problema_da_mensagem([boa], HONORARIOS, boa, toque)


def test_nao_expoe_internacao_nem_inventa_combinado():
    toque = agente.Toque(passo=1, total=4, horas=24, etapa="closer", familia="bpc_infantil")
    for texto, motivo in (("Você já ficou internado umas vezes.\n\nPodemos começar?", "expõe a pessoa"),
                          ("Voltei como combinamos para falar do seu caso.\n\nPodemos começar?", "combinaram de voltar")):
        assert motivo in agente.problema_da_mensagem([texto], HONORARIOS, texto, toque)
