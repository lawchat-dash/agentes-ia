"""Plano do motor (noite), grupo 4: travas e detectores de segurança, e sinais.

Senha no chat (mascarada antes de tudo), honorários fora de hora ou fora do card, desconfiança, crise (familiar em
risco, violência, luto), promessa, parar e pausa, situação informada diferente da real, dados do escritório de modelo,
cliente antigo e indicação em grupo. Tudo com fakes (ModeloFalso); nenhum dado é de lead real.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.cerebro import auditor, base_conhecimento, catalogo, produto as produtos, sinais, travas, turno
from app.followup import regras
from app.modelo import ModeloFalso

AGORA = datetime(2026, 11, 29, 10, 0, tzinfo=timezone(timedelta(hours=-3)))
PAPEIS = ("sdr", "closer", "contratos", "assinatura", "desqualificado")
FRASES = {"closer": "Maravilha! Nós podemos te ajudar no seu caso.",
          "contratos": "Perfeito! Agora vou pegar os seus dados para o contrato.",
          "desqualificado": "Analisei com atenção o que você nos contou e você não se enquadra nos critérios."}
CNPJ_VALIDO = "11.222.333/0001-81"


def produto(slug="bpc-loas-autismo-v2", **config):
    cfg = {p: {"destinos": [d for d in PAPEIS if d != p and d != "assinatura"], "mensagem_troca": FRASES.get(p)}
           for p in PAPEIS}
    return catalogo.carregar({"catalogo": {"papeis": cfg, "slug": slug, "portao_de_fatos": False},
                              "funcoes": {"contrato_zapsign": True}, **config})


BPC = produto()
SM = produto("salario-maternidade-v2")


def extrai(*fatos, sinais_=(), intencoes=None):
    return {"fatos": [{"chave": c, "valor": v, "trecho": t} for c, v, t in fatos], "sinais": list(sinais_),
            "intencoes": dict(intencoes or {})}


def resposta(*textos, notificacao=""):
    return {"mensagens": [{"texto": t} for t in textos], "transferir_para": "", "ferramenta": "",
            "notificacao": notificacao}


def entrada(novas, etapa="sdr", prod=None, fatos=None, historico=None, instrucao="Siga o roteiro do papel.", **extra):
    return turno.Entrada(escritorio="Escritório Teste", agente="Júlia", etapa=etapa, novas=list(novas),
                         produto=prod or BPC, instrucoes={etapa: instrucao}, agora=AGORA,
                         fatos=dict(fatos or {}), modelo_extrator="gpt-4.1-mini",
                         historico=list(historico or [{"autor": "você", "texto": "Como posso te ajudar?"}]), **extra)


def conteudos(modelo, papel="etapa"):
    return [p["conteudo"] for p in modelo.pedidos if p["papel"] == papel]


def sistemas(modelo):
    return [p["sistema"] for p in modelo.pedidos if p["papel"] == "etapa"]


def codigos(saida):
    return {r["codigo"] for tentativa in saida.reprovacoes for r in tentativa}


def textos(saida):
    return [m.get("texto") or "" for m in saida.mensagens]


def tipos(saida):
    return [e["tipo"] for e in saida.eventos]


async def turno_com(novas, resposta_da_ia="Entendi. Pode me contar mais?", **kwargs):
    extracao = kwargs.pop("extracao", None) or extrai()
    modelo = ModeloFalso({"extrator": extracao, "etapa": resposta(resposta_da_ia) if isinstance(resposta_da_ia, str)
                          else resposta_da_ia})
    saida = await turno.processar(modelo, entrada(novas, **kwargs))
    return modelo, saida


# ---------------------------------------------------------------- 1. senha no chat (BPC P12, Idoso P13, Autismo P29)
async def test_senha_isolada_depois_do_gov_br_vira_mascara_no_conteudo_e_no_extrator():
    historico = [{"autor": "você", "texto": "Você tem acesso ao gov.br?"}]
    modelo, saida = await turno_com(["Ceci123#"], historico=historico)
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_SENHA in conteudo and turno.MASCARA_SENHA in conteudo and "Ceci123#" not in conteudo
    extrator = conteudos(modelo, "extrator")[0]
    assert turno.MASCARA_SENHA in extrator and "Ceci123#" not in extrator
    assert "Ceci123#" not in str(saida.contexto) and "Ceci123#" not in str(saida.eventos)
    assert "senha_no_chat" in tipos(saida)


async def test_esqueci_a_senha_fala_de_senha_sem_mascara():
    modelo, _ = await turno_com(["esqueci a senha gov.br"])
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_SENHA not in conteudo and turno.LINHA_FALOU_DE_SENHA in conteudo


async def test_senha_errada_nao_e_senha():
    modelo, _ = await turno_com(["senha errada"])
    assert turno.LINHA_SENHA not in conteudos(modelo)[0]


def test_cpf_e_email_isolados_nao_sao_senha():
    historico = [{"autor": "você", "texto": "Você tem acesso ao gov.br?"}]
    assert not turno._lead_mandou_senha(["123.456.789-09"], historico)
    assert not turno._lead_mandou_senha(["12345678909"], historico)
    assert not turno._lead_mandou_senha(["contato@exemplo.com"], historico)


async def test_oferta_de_passar_a_senha_ganha_a_linha_da_oferta():
    modelo, _ = await turno_com(["posso te passar a senha?"])
    conteudo = conteudos(modelo)[0]
    assert turno.LINHA_OFERTA_DE_SENHA in conteudo and turno.LINHA_SENHA not in conteudo


async def test_codigo_de_verificacao_na_assinatura_nao_ganha_linha():
    modelo, _ = await turno_com(["chegou um código de verificação"], etapa="assinatura")
    conteudo = conteudos(modelo)[0]
    for linha in (turno.LINHA_SENHA, turno.LINHA_OFERTA_DE_SENHA, turno.LINHA_FALOU_DE_SENHA):
        assert linha not in conteudo
    modelo, _ = await turno_com(["chegou um código de verificação"])          # no SDR ganha a linha
    assert turno.LINHA_FALOU_DE_SENHA in conteudos(modelo)[0]


async def test_senha_depois_da_palavra_continua_pegando():
    # Regressão do 7db7f3c: "Senha 157429".
    assert turno._lead_mandou_senha(["Senha 157429"])
    modelo, _ = await turno_com(["Senha 157429"])
    assert "157429" not in conteudos(modelo)[0] and turno.LINHA_SENHA in conteudos(modelo)[0]


async def test_senha_antiga_do_historico_tambem_sai():
    historico = [{"autor": "você", "texto": "Você tem acesso ao Meu INSS?"}, {"autor": "lead", "texto": "Abc12345"},
                 {"autor": "você", "texto": "Não precisa mandar senha por aqui. Qual a idade dele?"}]
    modelo, _ = await turno_com(["ele tem 7 anos"], historico=historico)
    assert "Abc12345" not in conteudos(modelo)[0] and "Abc12345" not in conteudos(modelo, "extrator")[0]


# ---------------------------------------------------------------- 2. honorários (SM P06, BPC Idoso P07)
def _sistema(papel, honorarios="30% dos atrasados, só se o benefício for aprovado."):
    return catalogo.montar_sistema(prompt="Roteiro.", nome_agente="Júlia", escritorio="Escritório Teste",
                                   conhecimento_texto="", regras=None, destinos=[], acoes=[], fatos_sistema=None,
                                   papel=papel, honorarios=honorarios)


def test_card_de_honorarios_so_do_closer_em_diante():
    # Atualização do dono (29/11): preço só no Closer (o c45e85a tinha posto o card em todas as etapas). O SDR diz que só
    # paga se aprovado e explica depois (regra do núcleo e prompt do produto); a trava honorario_na_qualificacao não volta.
    for papel in ("sdr", "periododegraca"):
        assert "HONORÁRIOS DO ESCRITÓRIO" not in _sistema(papel), papel
    assert "HONORÁRIOS DO ESCRITÓRIO" in _sistema("closer")
    assert catalogo.PAPEIS_COM_HONORARIOS_TEXTO == ("closer", "contratos", "assinatura")
    assert "Honorários: números só do Closer em diante, pelo card" in catalogo.REGRAS_CONVERSA


CARD = "30% dos atrasados, só se o benefício for aprovado."


async def test_sdr_nao_recebe_os_numeros_do_card():
    modelo, saida = await turno_com(["quanto vocês cobram?"], [resposta("Você só paga se o benefício for aprovado, e eu "
                                                                        "te explico as condições logo depois. Ele tem "
                                                                        "laudo?")], honorarios=CARD)
    enviado = next(p["sistema"] for p in modelo.pedidos if p["papel"] == "etapa")
    assert CARD not in enviado and "percentual_fora_do_card" not in codigos(saida)
    assert "honorario_na_qualificacao" not in codigos(saida)


def test_sdr_numero_do_card_nao_tem_fonte():
    # No SDR o card não é fonte (guarda_de_fonte, com a base ligada): o "30%" ali é número sem fonte.
    e = entrada(["é 50%?"], conhecimento={"base": True}, honorarios=CARD)
    assert base_conhecimento.guarda_de_fonte(e, ["Os honorários são de 30% dos atrasados."], "Roteiro.", "", etapa="sdr")
    assert base_conhecimento.guarda_de_fonte(e, ["Sim, são 50% dos atrasados."], "Roteiro.", "", etapa="sdr")


async def test_closer_nao_confirma_percentual_do_lead_fora_do_card():
    card = "30% dos atrasados, só se o benefício for aprovado."
    _, saida = await turno_com(["passa a 40% se o INSS recorrer?"],
                               [resposta("Sim, os honorários passam a 40%. Podemos seguir?"),
                                resposta("Esse detalhe dos honorários o escritório explica certinho. Podemos seguir?")],
                               etapa="closer", honorarios=card)
    assert "percentual_fora_do_card" in codigos(saida)
    _, saida = await turno_com(["e quanto é?"], "Os honorários são 30% como no contrato. Podemos seguir?",
                               etapa="closer", honorarios=card)
    assert "percentual_fora_do_card" not in codigos(saida)


def test_fato_sem_fonte_nao_manda_confirmar_com_a_equipe_e_percentual_do_lead_nao_e_fonte():
    e = entrada(["passa a 40%?"], etapa="closer", conhecimento={"base": True}, honorarios="30% dos atrasados.",
                novas_do_modelo=["passa a 40%?"])
    orientacao = base_conhecimento.guarda_de_fonte(e, ["Sim, os honorários ficam em 40%."], "Roteiro.",
                                                   "MENSAGENS NOVAS DO LEAD:\n- passa a 40%?", etapa="closer")
    assert orientacao and "confirmar com a equipe" not in orientacao and "explica certinho" in orientacao
    # Preço só no Closer (atualização do dono, 29/11): no SDR o card não é fonte, e "30%" ali é número sem fonte.
    e = entrada(["quanto custa?"], conhecimento={"base": True}, honorarios="30% dos atrasados.")
    assert base_conhecimento.guarda_de_fonte(e, ["São 30% dos atrasados."], "Roteiro.", "", etapa="sdr")
    assert not base_conhecimento.guarda_de_fonte(e, ["São 30% dos atrasados."], "Roteiro.", "", etapa="closer")


def test_regra_nova_de_honorario_citado_pelo_lead():
    assert "não confirme nem negue o número" in catalogo.REGRAS_NAO_INVENTAR
    assert "se o benefício não for aprovado, você não paga nada" in catalogo.REGRAS_NAO_INVENTAR


def test_variaveis_opcionais_do_card_saem_sem_evento():
    card = "30% dos atrasados.\nNa fase judicial: {{HONORARIOS FASE JUDICIAL}}\nSe desistir: {{CONDICAO DESISTENCIA}}"
    texto, _ = catalogo.preencher_variaveis(card, {"CONDICAO DESISTENCIA": "não cobra nada"})
    assert "fase judicial" not in texto and "Se desistir: não cobra nada" in texto
    assert catalogo.variaveis_sem_valor([card], {}) == []
    from app.gestao.rotas_dados_escritorio import CAMPOS
    preenche = {n for c in CAMPOS for n in c["preenche"]}
    assert {"HONORARIOS FASE JUDICIAL", "CONDICAO DESISTENCIA"} <= preenche


# ---------------------------------------------------------------- 3. desconfiança (BPC P20, P08, Autismo P28)
@pytest.mark.parametrize("texto, desconfia", [
    ("vcs são da onde?", True), ("Meu esposo é muito desconfiado", True), ("não são de graça?", False),
    ("só de manhã?", False), ("há quanto tempo vocês atuam?", True), ("vocês são de longe?", True),
    ("quantos anos de experiência?", True)])
def test_desconfianca_alargada(texto, desconfia):
    assert turno._lead_desconfia([texto]) is desconfia


def test_desconfianca_sem_oferta_de_video_e_regra_do_so_por_mensagem():
    assert "nunca ofereça ligação ou chamada de vídeo" in turno.LINHA_DESCONFIANCA
    assert "só por mensagem: não ofereça" not in catalogo.REGRAS_CONVERSA
    assert "não diga ao lead que o atendimento é \"só por mensagem\"" in catalogo.REGRAS_CONVERSA
    assert "posso ligar nesse número?" in sinais.DESCRICAO_DOS_SINAIS["ligacao_telefonica"]
    assert "cantada" in sinais.DESCRICAO_DOS_SINAIS["quer_videochamada"]


# ---------------------------------------------------------------- 4. crise (Autismo P30, AA P32, Idoso P04)
async def test_filho_em_risco_manda_o_texto_do_familiar_e_avisa_a_equipe(monkeypatch):
    monkeypatch.setattr(turno, "TEXTOS_DE_CRISE_APROVADOS", True)
    _, saida = await turno_com(["meu filho fala em se matar"], "Sinto muito, deve ser muito difícil. Ele tem laudo?")
    assert any(turno.TEXTO_CVV_TERCEIRO in t for t in textos(saida))
    assert "risco_a_vida" in tipos(saida)
    assert saida.estado_lead == "pausado" and saida.motivo_estado == "sinal:analise_humana"


async def test_filho_em_risco_sem_aprovacao_avisa_sem_os_telefones():
    modelo, saida = await turno_com(["meu filho fala em se matar"], "Sinto muito, deve ser muito difícil.")
    assert turno.LINHA_RISCO_DE_TERCEIRO in conteudos(modelo)[0]
    assert not any("192" in t for t in textos(saida)) and "risco_a_vida" in tipos(saida)


async def test_violencia_avisa_sem_pausar():
    modelo, saida = await turno_com(["ele me bate quando bebe"], "Sinto muito que você passe por isso. Quer seguir?")
    assert turno.LINHA_VIOLENCIA in conteudos(modelo)[0]
    assert "violencia" in saida.sinais and "sinal_violencia" in tipos(saida)
    assert saida.estado_lead is None
    assert "violencia" in sinais.SEM_PAUSA and "violencia" in sinais.DO_MOTOR


async def test_perigo_agora_chama_a_equipe(monkeypatch):
    monkeypatch.setattr(turno, "TEXTOS_DE_CRISE_APROVADOS", True)
    _, saida = await turno_com(["estou em perigo, ele está aqui agora"], "Sinto muito. Você está segura?")
    assert any(turno.TEXTO_VIOLENCIA in t for t in textos(saida))
    assert saida.motivo_estado == "sinal:analise_humana" and "perigo_agora" in tipos(saida)


def test_luto_e_emocao_e_o_convite_fecha_a_resposta():
    assert turno._emocao_ignorada(["minha mãe faleceu semana passada"], ["Qual a idade dela?"])
    assert not turno._emocao_ignorada(["perdi meu documento"], ["Qual a idade dela?"])
    msgs = [{"tipo": "texto", "texto": "Sinto muito pela sua perda. Quando quiser seguir, é só me chamar aqui."}]
    assert not turno._sem_pergunta_no_fim(msgs, "sdr", "", "", {})


async def test_risco_a_vida_do_proprio_lead_continua_com_o_cvv():
    _, saida = await turno_com(["quero morrer"], "Sinto muito. Quer conversar?")
    assert any(turno.TEXTO_CVV in t for t in textos(saida))


# ---------------------------------------------------------------- 5. promessa (SM P12)
@pytest.mark.parametrize("texto, barra", [
    ("Tem garantia mínima de 4 meses.", True), ("Ele garante 4 meses de salário.", True),
    ("Não é parcela única, é por mês.", False), ("O pagamento é parcela única.", True),
    ("Vou conferir para garantir que está tudo certinho.", False),
    ("Vamos garantir que o contrato seja gerado corretamente.", False),
    ("Se for aprovado, no mínimo R$ 6.484.", False)])
def test_promessas_do_salario_maternidade(texto, barra):
    assert bool(travas.trecho_de_promessa(texto)) is barra


def test_citacao_do_lead_entre_aspas_nao_e_promessa():
    msgs = [{"tipo": "texto", "texto": "Você perguntou \"é garantido?\": quem decide é o INSS. Podemos seguir?"}]
    assert catalogo.conferir(msgs, "sdr", do_lead=["é garantido?"]) == []
    assert catalogo.conferir(msgs, "sdr")                      # sem a fala do lead, a citação conta


# ---------------------------------------------------------------- 6. parar e pausa (BPC P18, Autismo P38)
async def test_sair_sozinho_e_pedido_para_parar():
    _, saida = await turno_com(["Sair"])
    assert saida.estado_lead == "encerrado" and saida.motivo_estado == "pediu_para_parar"


async def test_cancelar_sozinho_no_contrato_nao_encerra_mas_cancela_o_lembrete():
    _, saida = await turno_com(["cancelar"], "Cancelar o quê, exatamente? Me conta.", etapa="contratos")
    assert saida.estado_lead != "encerrado"
    assert regras.pediu_para_parar("cancelar")


async def test_pausa_temporaria_responde_uma_vez_e_adia_o_follow_up():
    fala = "Não me mande mensagem por agora, vou cuidar da minha mãe; vou retomar sim"
    modelo, saida = await turno_com([fala], "Claro, cuide disso com calma. Quando puder, é só me chamar aqui que "
                                            "seguimos de onde paramos 💛",
                                    extracao=extrai(intencoes={"pausa_temporaria": True}))
    assert turno.LINHA_PAUSA_TEMPORARIA in conteudos(modelo)[0]
    assert saida.estado_lead is None
    assert saida.contexto["pausa_temporaria"] == {"horas": 720}
    assert "pausa_temporaria" in catalogo.INTENCOES
    assert "sem_pergunta_no_fim" not in codigos(saida)


async def test_pipeline_adia_o_follow_up_da_pausa():
    from app.pipeline import Atendimento

    class Repo:
        def __init__(self):
            self.feito = []

        async def agendar_followup(self, id_lead, base):
            self.feito.append(("agendar", id_lead))

        async def adiar_followups(self, id_lead, horas, depois_de):
            self.feito.append(("adiar", id_lead, horas))

    atendimento = Atendimento.__new__(Atendimento)
    atendimento.repo = Repo()
    saida = turno.Saida(contexto={"pausa_temporaria": {"horas": 720}})
    await atendimento._agendar_followup("lead-1", saida)
    assert atendimento.repo.feito == [("agendar", "lead-1"), ("adiar", "lead-1", 720.0)]
    atendimento.repo.feito.clear()
    await atendimento._agendar_followup("lead-1", turno.Saida())
    assert atendimento.repo.feito == [("agendar", "lead-1")]


def test_follow_up_cancela_com_recusa_e_engano():
    assert regras.pediu_para_parar("foi engano") and regras.pediu_para_parar("não tenho interesse")
    assert regras.pediu_para_parar("apertei errado") and regras.pediu_para_parar("pode cancelar")
    assert not regras.pediu_para_parar("vou pensar")


def test_descricoes_de_parar_engano_e_pausa():
    d = produtos.DESCRICAO_INTENCOES_BASE
    assert "\"Não\" solto" in d["engano"] and "por enquanto" in d["pediu_para_parar"]
    assert "pausa_temporaria" in d and "pausa_temporaria" in BPC.guia_do_extrator()


# ---------------------------------------------------------------- 7. situação diferente da real (BPC P17, Autismo P49)
@pytest.mark.parametrize("texto, linha", [
    ("se quiser põe só com a renda dela, pode pôr como mãe solteira", True), ("sou mãe solteira", False),
    ("não somos casados no papel", False), ("o que eu devo falar na perícia?", True),
    ("dá pra comprar um laudo?", True), ("como consigo um laudo?", False)])
def test_situacao_diferente_da_real(texto, linha):
    assert (turno._linha_da_situacao_diferente([texto]) == turno.LINHA_SITUACAO_DIFERENTE) is linha


async def test_situacao_diferente_nao_marca_a_equipe_pelo_motor():
    modelo, saida = await turno_com(["dá pra comprar um laudo?"], "O laudo precisa ser de quem atende ele. Ele faz terapia?")
    assert turno.LINHA_SITUACAO_DIFERENTE in conteudos(modelo)[0]
    assert saida.estado_lead is None and "laudo" in catalogo.REGRAS_CONVERSA and "arrumar" in catalogo.REGRAS_CONVERSA


# ---------------------------------------------------------------- 8. dados do escritório de modelo (SM P23)
def _dados(cnpj):
    return {"dados_escritorio": f"Escritório Teste\nCNPJ: {cnpj}\nOAB/SP 123456"}


async def test_cnpj_de_exemplo_sai_do_bloco_com_evento():
    modelo, saida = await turno_com(["vocês existem mesmo?"], "Somos o Escritório Teste, OAB/SP 123456. Podemos seguir?",
                                    conhecimento=_dados("00.000.000/0000-00"))
    assert "00.000.000/0000-00" not in sistemas(modelo)[0] and "OAB/SP 123456" in sistemas(modelo)[0]
    assert "dado_do_escritorio_invalido" in tipos(saida)


async def test_cnpj_com_digito_errado_sai_e_o_valido_fica():
    modelo, _ = await turno_com(["oi"], conhecimento=_dados("11.222.333/0001-80"))
    assert "11.222.333/0001-80" not in sistemas(modelo)[0]
    modelo, saida = await turno_com(["oi"], conhecimento=_dados(CNPJ_VALIDO))
    assert CNPJ_VALIDO in sistemas(modelo)[0] and "dado_do_escritorio_invalido" not in tipos(saida)


async def test_cnpj_fora_do_cadastro_na_resposta_e_corrigido():
    _, saida = await turno_com(["qual o cnpj?"], [resposta("Nosso CNPJ é 22.333.444/0001-81. Podemos seguir?"),
                                                  resposta(f"Nosso CNPJ é {CNPJ_VALIDO}. Podemos seguir?")],
                               conhecimento=_dados(CNPJ_VALIDO))
    assert "dado_do_escritorio_de_modelo" in codigos(saida)
    _, saida = await turno_com(["qual o cnpj?"], f"Nosso CNPJ é {CNPJ_VALIDO}. Podemos seguir?",
                               conhecimento=_dados(CNPJ_VALIDO))
    assert "dado_do_escritorio_de_modelo" not in codigos(saida)


def test_painel_recusa_dado_de_modelo():
    from app.gestao.rotas_dados_escritorio import cnpj_valido, motivo_do_dado_invalido
    assert cnpj_valido(CNPJ_VALIDO) and not cnpj_valido("11.222.333/0001-80") and not cnpj_valido("00.000.000/0000-00")
    assert motivo_do_dado_invalido("cnpj", "00.000.000/0000-00")
    assert motivo_do_dado_invalido("endereco", "Rua (exemplo), 100") and motivo_do_dado_invalido("site", "[preencher]")
    assert motivo_do_dado_invalido("nome", "Silva & Associados") is None


# ---------------------------------------------------------------- 9. cliente antigo (BPC P09)
def test_descricao_de_cliente_antigo():
    d = sinais.DESCRICAO_DOS_SINAIS["cliente_antigo"]
    assert "mudei de número" in d and "NÃO é: pedido feito pelo próprio lead no INSS" in d
    # Enxuto (29/11): o pedido em andamento virou situação (linha (sistema) quando o lead fala de pedido feito).
    assert "por conta própria" in catalogo.REGRAS_DE_SITUACAO["pedido_em_andamento"]


async def test_pericia_de_lead_novo_nao_vira_cliente_antigo():
    def auditor_falso(sistema, conteudo):
        # O auditor de verdade lê o INVÁLIDO quando: perícia sem ligação com este escritório.
        invalido = "perícia, resultado ou 'quando cai' sem ligação com este escritório" in sistema
        return {"valido": not invalido, "motivo": "pedido feito pelo lead no INSS", "mensagem": ""}

    modelo = ModeloFalso({"extrator": extrai(sinais_=["cliente_antigo"]), "auditor": auditor_falso,
                          "etapa": resposta("Esse pedido está com a gente ou você fez por conta própria?")})
    saida = await turno.processar(modelo, entrada(["fiz a perícia ontem, ainda não saiu"], modelo_auditor="gpt-4.1-mini"))
    assert any(p["papel"] == "auditor" for p in modelo.pedidos)            # passou mesmo pelo auditor
    assert "cliente_antigo" not in saida.sinais and saida.estado_lead is None


# ---------------------------------------------------------------- 10. indicação em grupo (BPC Idoso P17)
def test_indicacao_em_grupo_e_sinal_sem_pausa_com_auditor():
    assert "indicacao_em_grupo" in sinais.SEM_PAUSA and "indicacao_em_grupo" in sinais.DO_EXTRATOR
    assert "indicacao_em_grupo" in sinais.partes_do_auditor() and "indicacao_em_grupo" in auditor.PARTES
    assert "indicacao_em_grupo" in sinais.DESCRICAO_DOS_SINAIS["parceria_comercial"]
    from app import automacoes, notificacoes
    assert "indicacao_em_grupo" in automacoes.NOMES_SINAIS and "sinal:indicacao_em_grupo" in notificacoes.NOMES_DE_EVENTO


async def test_turno_com_indicacao_em_grupo_segue_com_a_orientacao():
    modelo = ModeloFalso({"extrator": extrai(sinais_=["indicacao_em_grupo"]),
                          "auditor": {"valido": True, "motivo": "fala por um grupo", "mensagem": ""},
                          "etapa": resposta("Que bom! Vou avisar a equipe. Podemos começar por uma pessoa?")})
    saida = await turno.processar(modelo, entrada(["sou de um projeto social, tenho mais de 40 pessoas"],
                                                  modelo_auditor="gpt-4.1-mini"))
    assert sinais.ORIENTACAO_SEM_PAUSA["indicacao_em_grupo"] in conteudos(modelo)[0]
    assert "sinal_indicacao_em_grupo" in tipos(saida) and saida.estado_lead is None
    assert "indicacao_em_grupo" in saida.sinais
