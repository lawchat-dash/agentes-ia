"""Relatório de atendimento em PDF: contas de expediente, pontos medidos, validação da leitura, edições da revisão e o desenho.

Sem banco e sem IA: as conversas são inventadas e o leitor é falso. O que passa pelo banco está em test_relatorios_atendimento_painel.py.
"""

import asyncio
import io
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.gestao import atendimento_calculo as calculo
from app.gestao import atendimento_leitura as leitura
from app.gestao import atendimento_pontos as pontos
from app.gestao import atendimento_relatorio as relatorio
from app.gestao.atendimento_dados import Conversa, DadosDaConta, Mensagem, de_json, esconder_senhas, fala_limpa, nome_do_lead, nome_para_ver, para_json

BRT = calculo.BRASILIA
SEG = datetime(2026, 12, 14, 9, tzinfo=BRT)                 # segunda-feira comum
DE, ATE = date(2026, 12, 14), date(2026, 12, 18)
INI, FIM = relatorio.janela(DE, ATE)
AGORA = datetime(2026, 12, 21, 12, tzinfo=BRT)


def conversa(id_="lead-1", falas=(), *, nome="Ana Modelo", etapa="sdr", perfil=None, assinou=None, chamados=(), marcas=(), contrato=None, motivo="",
             estado="ativo", desq=None, produto="Auxílio-Acidente"):
    """falas: (minutos desde segunda às 9h, autor, texto[, tipo])."""
    em = lambda m: SEG + timedelta(minutes=m)                                                                            # noqa: E731
    msgs = [Mensagem(f"{id_}-m{i}", autor, (resto or ["texto"])[0], texto, em(minuto)) for i, (minuto, autor, texto, *resto) in enumerate(falas, 1)]
    linha = {"produto": produto, "assinado_em": em(assinou) if assinou is not None else None, "em_n2": em(perfil) if perfil is not None else None,
             "desq_em": em(desq) if desq is not None else None, "criado_em": msgs[0].em if msgs else SEG}
    return Conversa(id=id_, nome=nome, linha=linha, etapa=etapa, estado=estado, motivo=motivo, msgs=msgs, marcas=set(marcas),
                    chamados=[{"tipo": t, "em": em(m), "pausa": p} for m, t, p in chamados],
                    contrato={"gerado_em": em(contrato[0]), "assinado_em": em(contrato[1]) if contrato[1] is not None else None, "situacao": "gerado"} if contrato else None)


def conta(*conversas, erros=()):
    return DadosDaConta("conta-1", "Modelo Advocacia", {"dominio_helena": "exemplo"}, SimpleNamespace(erros=list(erros)), list(conversas), AGORA)


def medir(*conversas):
    return pontos.medidos(conta(*conversas), INI, FIM, AGORA)


# ------------------------------------------------------------------ calendário
def test_feriados_moveis_e_vesperas():
    assert {date(2026, 2, 16), date(2026, 2, 17), date(2026, 4, 3), date(2026, 6, 4), date(2026, 12, 25)} <= calculo.feriados(2026)
    assert calculo.expediente(date(2026, 12, 24)) == (8, 12) and calculo.expediente(date(2026, 12, 25)) is None
    assert calculo.expediente(date(2026, 12, 19)) is None and calculo.expediente(date(2026, 12, 21)) == (8, 18)
    assert [x["nome"] for x in calculo.datas_festivas(date(2026, 12, 19), date(2026, 12, 25))] == ["véspera de Natal", "Natal"]


def test_tempo_util_nao_conta_noite_nem_fim_de_semana():
    sexta, sabado = datetime(2026, 12, 18, 17, 30, tzinfo=BRT), datetime(2026, 12, 19, 22, tzinfo=BRT)
    segunda = datetime(2026, 12, 21, 8, 30, tzinfo=BRT)
    assert calculo.minutos_uteis(sexta, segunda) == 60 and calculo.minutos_uteis(sabado, segunda) == 30
    assert calculo.minutos_uteis(datetime(2026, 12, 24, 11, tzinfo=BRT), datetime(2026, 12, 28, 9, tzinfo=BRT)) == 120
    assert [calculo.duracao(m) for m in (45, 60, 80, 300, 600, 1300)] == ["45 min", "1 h", "1 h 20", "5 h", "1 dia útil", "2 dias úteis"]
    assert calculo.prazo(200) == "3 h 20 de expediente" and calculo.prazo(1300) == "2 dias úteis"


@pytest.mark.parametrize("texto", ["Ok, obrigada", "Boa noite", "Tá bom, muito obrigado", "👍", "Não preciso mais, obrigada", "Feliz Natal para você e sua família",
                                   "https://exemplo.com/video"])
def test_despedida_nao_espera_resposta(texto):
    assert calculo.pede_resposta([Mensagem("1", "lead", "texto", texto, SEG)]) is False


@pytest.mark.parametrize("texto", ["Podem me ligar?", "Mandei o laudo", "Não quero perder o prazo", "ok?", "Já assinei"])
def test_pergunta_e_informacao_esperam_resposta(texto):
    assert calculo.pede_resposta([Mensagem("1", "lead", "texto", texto, SEG)]) is True


def test_espera_comeca_na_mensagem_que_pede_resposta():
    c = conversa(falas=[(0, "equipe", "Me manda o laudo?"), (5, "lead", "Ok"), (300, "lead", "Mandei, conseguem ver?"), (330, "equipe", "Vi sim")])
    [e] = calculo.esperas(c, INI, FIM, AGORA)
    assert e.uteis == 30 and e.vez == "equipe" and len(e.msgs) == 1
    # quem já esperava da semana anterior e escreveu de novo conta a partir da mensagem nova
    antes = -3 * 24 * 60
    c = conversa(falas=[(antes, "equipe", "Vou ver e te falo"), (antes + 5, "lead", "Tem novidade?"), (60, "lead", "Oi, conseguiram ver?")])
    [e] = calculo.esperas(c, INI, FIM, AGORA)
    assert e.em == SEG + timedelta(minutes=60) and e.respondeu is None


# ------------------------------------------------------------------ pontos medidos
def test_cada_lead_entra_uma_vez_no_caso_mais_serio():
    c = conversa(etapa="assinatura", perfil=10, contrato=(20, None), chamados=[(31, "pediu_humano", True)],
                 falas=[(0, "lead", "Oi"), (1, "ia", "Oi!"), (20, "ia", "Segue o contrato"), (30, "lead", "Quero falar com uma pessoa")])
    [p] = medir(c)
    assert p["tipo"] == "chamado_sem_resposta" and p["peso"] == "alto" and p["aberto"] and p["mensagens"] == ["lead-1-m4"]


def test_contrato_e_proposta_sem_contato():
    contrato = conversa("a", etapa="assinatura", perfil=10, contrato=(20, None), falas=[(0, "lead", "Oi"), (20, "ia", "Segue o contrato"), (25, "lead", "Vou ler")])
    proposta = conversa("b", etapa="closer", perfil=10, falas=[(0, "lead", "Oi"), (10, "ia", "Explico como funciona"), (12, "lead", "Entendi")])
    assert {p["lead"]: p["tipo"] for p in medir(contrato, proposta)} == {"a": "contrato_sem_contato", "b": "proposta_sem_contato"}
    # quem assinou, quem foi dispensado, quem clicou por engano e quem a equipe já chamou não entram
    assinou = conversa("c", etapa="assinado", perfil=10, assinou=40, contrato=(20, 40), falas=[(0, "lead", "Oi"), (20, "ia", "Segue o contrato"), (40, "lead", "Assinei")])
    fora = conversa("d", etapa="desqualificado", desq=10, falas=[(0, "lead", "Oi"), (10, "ia", "Não dá para seguir")])
    engano = conversa("e", etapa="closer", perfil=10, marcas=["engano"], falas=[(0, "lead", "Apertei errado")])
    chamou = conversa("f", etapa="assinatura", perfil=10, contrato=(20, None), falas=[(0, "lead", "Oi"), (20, "ia", "Segue"), (90, "equipe", "Conseguiu assinar?")])
    assert medir(assinou, fora, engano, chamou) == []


def test_contato_salvo_como_cliente_nao_entra_como_lead_parado():
    falas = [(0, "lead", "Oi"), (10, "ia", "Explico como funciona"), (12, "lead", "Entendi")]
    assert medir(conversa("a", nome="Cliente Ana", etapa="closer", perfil=10, falas=falas)) == []
    assert [p["tipo"] for p in medir(conversa("b", nome="Ana Clientela", etapa="closer", perfil=10, falas=falas))] == ["proposta_sem_contato"]


def test_ia_desligada_equipe_sem_resposta_e_cliente():
    desligada = conversa("a", motivo="desativada_pela_equipe", falas=[(0, "lead", "Oi"), (1, "ia", "Oi!"), (9, "lead", "Tenho direito?")])
    parou = conversa("b", falas=[(0, "lead", "Oi"), (1, "ia", "Oi!"), (5, "equipe", "Aqui é do escritório"), (9, "lead", "Posso mandar o laudo?")])
    cliente = conversa("c", etapa="assinado", assinou=5, falas=[(0, "lead", "Oi"), (4, "ia", "Segue o contrato"), (60, "equipe", "Recebido"), (90, "lead", "E agora, o que faço?")])
    achados = {p["lead"]: p for p in medir(desligada, parou, cliente)}
    assert {k: v["tipo"] for k, v in achados.items()} == {"a": "ia_desligada", "b": "equipe_sem_resposta", "c": "cliente_sem_resposta"}
    assert achados["c"]["peso"] == "medio" and "ainda não teve resposta" in achados["b"]["o_que_houve"]


def test_erro_registrado_vira_ponto_sem_termo_interno():
    c = conversa(falas=[(0, "lead", "Foi em 2020"), (1, "ia", "Em que ano foi?"), (3, "lead", "2020")])
    erro = {"id": "e1", "lead": c.id, "esc": "conta-1", "em": SEG + timedelta(minutes=1), "causa": "Perguntou o que o lead já tinha dito", "gravidade": "media",
            "lead_disse": "Foi em 2020", "ia_disse": "Em que ano foi?", "por_que": "Ele já tinha dito o ano.", "resolvido": True}
    [p] = pontos.registrados(conta(c, erros=[erro]), INI, FIM)
    assert p["tipo"] == "repetiu_pergunta" and p["peso"] == "medio" and p["corrigido"] and len(p["mensagens"]) == 2
    [p] = pontos.registrados(conta(c, erros=[erro | {"por_que": "O extrator perdeu o ano e a trava não pegou."}]), INI, FIM)
    assert p["o_que_houve"] == ""                                   # texto de quem mexe na IA nunca vai para o cliente


# ------------------------------------------------------------------ dados pessoais
def test_mascara_dado_pessoal_e_deixa_dinheiro():
    m = leitura.mascarar
    assert m("meu cpf é 123.456.789-09") == "meu cpf é [CPF]" and "[e-mail]" in m("manda em nome.teste@exemplo.com")
    assert m("minha senha: Abc12345").endswith("[oculta]") and "[link do contrato]" in m("https://app.zapsign.com.br/verificar/abc")
    assert "[número]" in m("me liga no (31) 98888-7777") and "[número]" in m("liga no +55 (31) 98888-7777")
    assert m("recebo R$ 1.850,00 e pediram 150.000 reais") == "recebo R$ 1.850,00 e pediram 150.000 reais"
    assert m("foi em 12/05/2021 às 14h30") == "foi em 12/05/2021 às 14h30"


def test_nome_do_lead_sem_enfeite():
    assert nome_do_lead("🌻 MARIA DA MODELO 🌻") == "Maria da Modelo" and nome_do_lead("5531988887777") == "Lead sem nome" and nome_do_lead(None) == "Lead sem nome"


@pytest.mark.parametrize("guardado, visto", [("cliente ANA MODELO - AUXI", "Ana Modelo"), ("ana.modelo", "Ana Modelo"), ("Bruno Modelo", "Bruno Modelo"), ("J.R.", "J.R")])
def test_nome_para_ver(guardado, visto):
    assert nome_para_ver(guardado) == visto


def test_fala_sem_marcacao_e_sem_recado_interno():
    assert fala_limpa("*Oi*, tudo _bem_?") == "Oi, tudo bem?" and fala_limpa("[mensagem aprovada] Olá") == "Olá" and fala_limpa("2 * 3 * 4") == "2 * 3 * 4"
    quiz = fala_limpa("[Formulário do quiz: use estas respostas]\n- Sofreu acidente? Sim\n- utm_source: x\n- Cidade: Modelo")
    assert quiz == "Respondeu ao formulário do anúncio: Sofreu acidente? Sim; Cidade: Modelo"


def test_senha_do_gov_nao_sai_do_banco():
    m = [Mensagem(str(i), a, "texto", t, SEG) for i, (a, t) in enumerate([("equipe", "Me passa a senha do gov?"), ("lead", "Modelo@2026"), ("lead", "Obrigado")])]
    esconder_senhas(m)
    assert [x.texto for x in m] == ["Me passa a senha do gov?", "[senha]", "Obrigado"]


# ------------------------------------------------------------------ a leitura só entra se a conversa provar
CHAT = [(0, "lead", "Oi, caí da escada em 2022"), (1, "ia", "Entendi. Em que ano foi o acidente?"), (4, "lead", "2022, já falei"), (5, "ia", "Você trabalhava registrado?"),
        (9, "lead", "Sim. Quanto vocês cobram?"), (10, "ia", "Me passa seu nome completo?"), (15, "lead", "Prefiro que alguém me ligue")]


def ponto_bruto(**mudou):
    return {"tipo": "repetiu_pergunta", "peso": "medio", "o_que_houve": "Ele disse o ano na primeira mensagem e a IA perguntou de novo.", "o_que_fazer": "Usar o que ele contou.",
            "mensagens": ["M01", "M02"], "trecho": "Em que ano foi o acidente?"} | mudou


def lida(*pontos_, fatos=(), c=None, **resto):
    c = c or conversa(falas=CHAT)
    bruto = {"id": "C001", "resumo": "Quer saber do benefício.", "motivo": "honorarios", "medidos": [], "pontos": list(pontos_), "bons": [],
             "retorno": {"prioridade": "nenhuma", "motivo": "", "mensagem": ""}, "assinou": False} | resto
    return leitura.ler_conversa(bruto, c, INI, FIM, list(fatos))


def test_ponto_provado_entra_com_o_id_real_da_mensagem():
    l, recusas = lida(ponto_bruto())
    assert recusas == [] and l["motivo"] == "honorarios" and l["conferida"] is False
    [p] = l["pontos"]
    assert p["mensagens"] == ["lead-1-m1", "lead-1-m2"] and p["prova"] == "lead-1-m2" and p["trecho"] == "Em que ano foi o acidente?"
    # código trocado, mas a frase existe na conversa: vale a mensagem de onde ela saiu
    [p] = lida(ponto_bruto(mensagens=["M04"]))[0]["pontos"]
    assert p["prova"] == "lead-1-m2" and "lead-1-m2" in p["mensagens"]


@pytest.mark.parametrize("mudou, motivo", [
    ({"mensagens": ["M99"]}, "mensagem que não existe"), ({"trecho": "Qual foi o ano do acidente?"}, "trecho que não está"),
    ({"o_que_houve": "Ele repetiu o ano 14 vezes para a atendente."}, "número que não está"), ({"tipo": "grosseria"}, "não existe"),
    ({"trecho": "2022, já falei"}, "trecho que não está"),          # no ponto da IA, o trecho tem de ser fala da IA
    ({"o_que_houve": "Curto."}, "sem texto")])
def test_ponto_sem_prova_fica_de_fora(mudou, motivo):
    l, recusas = lida(ponto_bruto(**mudou))
    assert l["pontos"] == [] and len(recusas) == 1 and motivo in recusas[0]


def test_ponto_com_mensagem_fora_do_periodo_fica_de_fora():
    c = conversa(falas=[(-1500, "ia", "Em que ano foi o acidente?"), *CHAT])
    l, recusas = lida(ponto_bruto(mensagens=["M01"]), c=c)          # a frase existe antes e dentro do período: fica com a citada, que é de antes
    assert l["pontos"] == [] and "fora do período" in recusas[0]


def test_no_maximo_tres_pontos_e_um_de_cada_tipo():
    varios = [ponto_bruto(), ponto_bruto(peso="alto"), ponto_bruto(tipo="fala_solta"), ponto_bruto(tipo="entendeu_errado", peso="alto"), ponto_bruto(tipo="abertura")]
    l, recusas = lida(*varios)
    assert [p["tipo"] for p in l["pontos"]] == ["repetiu_pergunta", "entendeu_errado", "fala_solta"] and len(recusas) == 2


def test_quem_errou_tem_de_ser_quem_falou():
    c = conversa(falas=[(0, "lead", "Quando sai a perícia?"), (3, "equipe", "Preciso do seu laudo urgente!"), (5, "automatica", "Envie o laudo hoje"), (8, "lead", "Já mandei")])
    base = {"o_que_houve": "A resposta pediu documento e não falou da perícia.", "mensagens": ["M01", "M02"]}
    ok, _ = lida(ponto_bruto(tipo="duvida_da_equipe", trecho="Quando sai a perícia?", **base), c=c)
    assert ok["pontos"][0]["lado"] == "equipe"
    assert lida(ponto_bruto(tipo="duvida_da_equipe", trecho="Quando sai a perícia?", **base | {"mensagens": ["M01"]}), c=c)[0]["pontos"] == []
    assert lida(ponto_bruto(tipo="tom_da_mensagem", trecho="Quando sai a perícia?", **base), c=c)[0]["pontos"] == []
    assert lida(ponto_bruto(tipo="aviso_automatico", trecho="Envie o laudo hoje", **base | {"mensagens": ["M03"]}), c=c)[0]["pontos"]


def test_medido_negado_sai_e_erro_fora_do_texto_continua():
    c = conversa(falas=CHAT)
    f = pontos.ponto("proposta_sem_contato", c, SEG, [c.msgs[-1]], "Parou na proposta.", aberto=True)
    e = pontos.ponto("repetiu_pergunta", c, SEG, [], "Perguntou de novo.", origem="registrado") | {"mensagens": ["mensagem-que-nao-veio"]}
    negar = [{"id": "F1", "procede": False, "por_que": "Ele pediu para falar outro dia."}, {"id": "E1", "procede": False, "por_que": "Não achei."}]
    l, recusas = lida(fatos=[("F1", f), ("E1", e)], c=c, medidos=negar)
    assert list(l["negados"]) == [leitura.chave_do_ponto(f)] and len(recusas) == 1 and "continua valendo" in recusas[0]


@pytest.mark.parametrize("mensagem, aceita", [
    ("Oi, tudo bem? Vi que você perguntou dos honorários. Posso te explicar por áudio?", True), ("Oi! Garantimos a sua vitória, vamos fechar?", False),
    ("Oi! São só R$ 500 para começar, vamos?", False), ("Oi! Já são 14 dias sem resposta, vamos continuar?", False), ("Oi", False)])
def test_mensagem_de_retorno_sem_promessa_nem_valor(mensagem, aceita):
    l, recusas = lida(retorno={"prioridade": "alta", "motivo": "Perguntou dos honorários.", "mensagem": mensagem})
    assert (l["retorno"] is not None) is aceita and bool(recusas) is not aceita


def test_quem_assinou_nunca_vira_retorno():
    c = conversa(etapa="assinado", assinou=12, falas=CHAT)
    l, _ = lida(c=c, retorno={"prioridade": "alta", "motivo": "Espera a equipe.", "mensagem": "Oi, vi a sua mensagem. Posso te ligar agora?"}, assinou=True)
    assert l["retorno"] is None and l["motivo"] is None and l["assinou"] is False


# ------------------------------------------------------------------ segunda leitura
def test_conferencia_tira_baixa_o_peso_e_nunca_aumenta():
    c = conversa(falas=CHAT)
    l, _ = lida(ponto_bruto(), ponto_bruto(tipo="fala_solta", peso="alto"), ponto_bruto(tipo="entendeu_errado", peso="medio"), c=c)
    leituras, por_id = {c.id: l}, {c.id: c}
    [lote] = leitura.lotes_de_conferencia(leituras, por_id, INI, FIM, AGORA)
    assert len(lote["ids"]) == 3 and "PONTO C001-P1 [fala_solta]" in lote["texto"]
    veredito = {"C001-P1": dict(fica=True, peso="medio", o_que_houve="A resposta não falou dos honorários que ele perguntou."), "C001-P2": dict(fica=True, peso="alto")}
    recusas = leitura.aplicar_conferencia({"pontos": [{"id": k, "por_que": "x", "o_que_houve": "", "o_que_fazer": ""} | v for k, v in veredito.items()]},
                                          lote, leituras, por_id, INI, FIM)
    assert [(p["tipo"], p["peso"]) for p in l["pontos"]] == [("fala_solta", "medio"), ("repetiu_pergunta", "medio")]
    assert l["pontos"][0]["o_que_houve"].startswith("A resposta não falou") and l["conferida"] and "sem veredito" in recusas[0]
    assert leitura.lotes_de_conferencia(leituras, por_id, INI, FIM, AGORA) == []        # já conferida não volta


# ------------------------------------------------------------------ o texto que a IA lê
def test_transcricao_mascara_marca_o_corte_no_lugar_e_divide():
    longas = [(i, "lead" if i % 2 else "ia", f"mensagem numero {i}") for i in range(130)]
    t = leitura.transcrever("C001", conversa(falas=longas), INI, FIM, [])
    linhas = t.splitlines()
    corte = next(i for i, x in enumerate(linhas) if "ficaram de fora 30 mensagens" in x)
    assert linhas[corte - 1].startswith("M20 ") and "numero 19" in linhas[corte - 1] and linhas[corte + 1].startswith("M21 ") and "numero 50" in linhas[corte + 1]
    ficha = "Nome completo: Fulano\nCPF: 123.456.789-09\nCEP: 30000-000\nEndereço: Rua X"
    assert "[ficha com os dados do contrato]" in leitura.transcrever("C001", conversa(falas=[(0, "lead", ficha)]), INI, FIM, [])
    lotes = leitura.lotes([conversa(f"l{i}", falas=CHAT) for i in range(6)], INI, FIM, {}, AGORA, tamanho=1500)
    assert len(lotes) > 1 and all(x["texto"].startswith("HOJE: seg, 21/12/2026") for x in lotes) and sum(len(x["ids"]) for x in lotes) == 6
    um = leitura.lotes([conversa(f"l{i}", falas=CHAT) for i in range(4)], INI, FIM, {}, AGORA)[0]
    a, b = leitura.dividir(um)
    assert list(a["ids"]) == ["C001", "C002"] and list(b["ids"]) == ["C003", "C004"] and "### C003" in b["texto"] and "### C003" not in a["texto"]


def test_escolhe_quem_tem_mais_a_dizer():
    so_oi = conversa("oi", falas=[(0, "lead", "Oi"), (1, "ia", "Oi!")])
    parado = conversa("parado", etapa="closer", perfil=5, falas=[(0, "lead", "Oi"), (1, "ia", "Explico"), (2, "lead", "Sim"), (3, "ia", "Posso?"), (4, "lead", "Pode")])
    comum = conversa("comum", falas=[(0, "lead", "Oi"), (1, "ia", "Oi"), (2, "lead", "Caí"), (3, "ia", "Quando?"), (4, "lead", "Ontem")])
    assert [c.id for c in leitura.escolher(conta(so_oi, comum, parado), INI, FIM, [])] == ["parado", "comum"]


def test_regua_dos_desqualificados_vale_na_leitura():
    """A régua do dono é uma só: se o texto da conferência mudar de lugar, este relatório não pode ficar sem ela."""
    assert "RÉGUA: AUXÍLIO-ACIDENTE" in leitura.SISTEMA_LEITURA and "RÉGUA: AUXÍLIO-ACIDENTE" in leitura.SISTEMA_CONFERENCIA
    assert 'use "duvida"' not in leitura.SISTEMA_LEITURA


def test_o_painel_nao_le_sozinho():
    """28/12 (dono): "vamos pelo método de leitura feita pelo Claude Code, sem custo de API"."""
    assert leitura.leitor_do_servidor() is None


# ------------------------------------------------------------------ o relatório fechado
NUMEROS = {
    "leads": 40, "contratos": 5, "contratos_de_antes": 1, "conversao": 10.0, "qualificados": 12, "qualificados_pct": 30.0, "desqualificados": 6, "gerados": 8,
    "gerados_assinados": 4, "conversas": 44, "so_primeira": 9, "so_primeira_pct": 22.5, "atendidos": 40,
    "dias": [{"dia": f"2026-12-{14 + i}", "rotulo": f"{14 + i}/12", "semana": calculo.SEMANA[i], "leads": 8, "contratos": 1} for i in range(5)],
    "funil": [{"nome": a, "n": b, "pct": b * 2.5} for a, b in (("Chegaram", 40), ("Conversaram", 31), ("Qualificados", 12), ("Receberam contrato", 8), ("Assinaram", 4))],
    "antes": {"leads": 30, "assinados": 3, "conversao": 10.0, "eficiencia": 25.0}, "comparado_com": "07/12 a 11/12",
    "fora_do_horario": {"leads": 18, "atendidos": 18, "pct": 45.0, "contratos": 2}, "horas_ate_assinar": 2.5,
    "lembretes": {"enviados": 20, "leads": 15, "voltaram": 6, "assinaram": 1},
    "equipe": {"conversas": 11, "mensagens": 40, "esperas": 14, "respondidas": 12, "mediana_min": 9, "ate_1h": 10, "ate_1h_pct": 71.4, "sem_resposta": 2, "contratos_com_equipe": 2},
    "auditadas": 0, "sem_erro_pct": None}


def montada():
    """(base, dados da conta) com três leads: um parado no contrato, um com erro registrado e um lido com ponto pequeno."""
    a = conversa("aaaaaaaa-1", nome="Ana Modelo", etapa="assinatura", perfil=10, contrato=(20, None), falas=[*CHAT, (20, "ia", "Segue o contrato"), (25, "lead", "Vou ler")])
    b = conversa("bbbbbbbb-2", nome="Bruno Modelo", falas=CHAT)
    c = conversa("cccccccc-3", nome="Carla Modelo", etapa="closer", perfil=10, falas=[*CHAT])
    erro = {"id": "e1", "lead": b.id, "esc": "conta-1", "em": SEG + timedelta(minutes=1), "causa": "Perguntou o que o lead já tinha dito", "gravidade": "media",
            "lead_disse": "caí da escada em 2022", "ia_disse": "Em que ano foi o acidente?", "por_que": "Ele já tinha dito o ano.", "resolvido": True}
    d = conta(a, b, c, erros=[erro])
    base = {"versao": relatorio.VERSAO, "conta": {"id": d.id, "nome": d.nome}, "de": DE.isoformat(), "ate": ATE.isoformat(), "lido_em": AGORA.isoformat(), "festivas": [],
            "numeros": NUMEROS, "medidos": pontos.medidos(d, INI, FIM, AGORA) + pontos.registrados(d, INI, FIM), "leituras": {},
            "leitura": {"situacao": "sem_leitura", "escolhidas": 3, "lidas": 0, "motivo": "", "recusados": []}, "sintese": None}
    return base, d


def com_leituras(base, d):
    for c in d.conversas:
        l, recusas = lida(ponto_bruto(peso="baixo" if c.id.startswith("c") else "medio"), c=c, bons=[
            {"tipo": "conduziu", "o_que_houve": "Levou a conversa até a ficha sem tropeço.", "mensagens": ["M04"]}] if c.id.startswith("a") else [],
            retorno={"prioridade": "alta", "motivo": "Perguntou dos honorários.", "mensagem": "Oi! Vi que você perguntou dos honorários. Posso te explicar por áudio?"})
        assert recusas == []
        base["leituras"][c.id] = l | {"conferida": True}
    base["leitura"] |= {"situacao": "lida", "lidas": 3}
    return base


def test_sem_leitura_o_relatorio_sai_com_o_que_foi_medido():
    base, d = montada()
    dados = relatorio.fechar(base, d)
    assert [(p["tipo"], p["incluir"]) for p in dados["pontos"]] == [("contrato_sem_contato", True), ("proposta_sem_contato", True), ("repetiu_pergunta", True)]
    assert [r["lead"][0] for r in dados["retornos"]] == ["a", "c"] and all(r["mensagem"] for r in dados["retornos"])
    t = relatorio.com_edicoes(dados)["textos"]
    assert t["resumo"]["travou"].startswith("2 leads ficaram sem contato") and "5 contratos assinados" in t["resumo"]["funcionou"]


def test_leitura_completa_o_ponto_em_vez_de_repetir():
    base, d = montada()
    dados = relatorio.fechar(com_leituras(base, d), d)
    por = {(p["lead"][0], p["tipo"]): p for p in dados["pontos"]}
    assert por["b", "repetiu_pergunta"]["origem"] == "leitura" and por["b", "repetiu_pergunta"]["corrigido"] is True     # o registro ganhou o texto do cliente
    assert sum(p["lead"].startswith("b") for p in dados["pontos"]) == 1
    assert por["c", "repetiu_pergunta"]["incluir"] is False and por["a", "repetiu_pergunta"]["incluir"] is True           # detalhe pequeno nasce fora do PDF
    assert len({p["id"] for p in dados["pontos"]}) == len(dados["pontos"]) and dados["bons"][0]["falas"]
    json.dumps(dados)                                                                                                       # tem de caber numa coluna jsonb


def test_edicoes_mudam_o_texto_e_sobrevivem_a_gerar_de_novo():
    base, d = montada()
    dados = relatorio.fechar(com_leituras(base, d), d)
    alvo = next(p["id"] for p in dados["pontos"] if p["tipo"] == "contrato_sem_contato")
    edicoes = {"pontos": {alvo: {"incluir": False}, "nao-existe": {"incluir": False}}, "retornos": {"aaaaaaaa-1": {"mensagem": "Oi, Ana! Posso te ligar?"}},
               "textos": {"resumo": {"proximo": "Ligar para a Ana."}, "grupos": {"proposta_sem_contato": {"fazer": "Ligar no mesmo dia."}}, "plano_equipe": [{"titulo": "Ligar", "texto": "Hoje."}]}}
    r = relatorio.com_edicoes(dados, edicoes)
    assert r["textos"]["resumo"]["travou"].startswith("1 lead ficou sem contato") and r["textos"]["resumo"]["proximo"] == "Ligar para a Ana."
    assert r["textos"]["plano_equipe"] == [{"titulo": "Ligar", "texto": "Hoje."}]
    assert next(x for x in r["retornos"] if x["lead"] == "aaaaaaaa-1")["mensagem"] == "Oi, Ana! Posso te ligar?"
    assert dados["pontos"][0]["incluir"] is True                                                                            # o original não muda
    de_novo = relatorio.com_edicoes(relatorio.fechar(base, d), edicoes)
    assert de_novo["textos"] == r["textos"]
    tela = relatorio.para_revisar(dados, edicoes)
    assert {g["tipo"] for g in tela["grupos"]} >= {"contrato_sem_contato", "proposta_sem_contato"}                          # o desmarcado continua na revisão
    assert next(g for g in tela["grupos"] if g["tipo"] == "proposta_sem_contato")["fazer"] == "Ligar no mesmo dia."
    assert relatorio.resumo(dados, edicoes)["pontos"]["equipe"] == relatorio.resumo(dados)["pontos"]["equipe"] - 1


def test_texto_apagado_volta_ao_original_e_a_frase_reescrita_vale_inteira():
    base, d = montada()
    dados = relatorio.fechar(com_leituras(base, d), d)
    p = next(x for x in dados["pontos"] if x["tipo"] == "contrato_sem_contato")
    r = relatorio.com_edicoes(dados, {"pontos": {p["id"]: {"o_que_houve": "", "o_que_fazer": ""}}})
    novo = next(x for x in r["pontos"] if x["id"] == p["id"])
    assert novo["o_que_houve"] == p["o_que_houve"] and novo["o_que_fazer"] == "" and "curto" in novo
    r = relatorio.com_edicoes(dados, {"pontos": {p["id"]: {"o_que_houve": "Ana recebeu o contrato e parou."}}})
    assert "curto" not in next(x for x in r["pontos"] if x["id"] == p["id"])


def test_sem_ponto_marcado_o_plano_do_lado_some():
    base, d = montada()
    dados = relatorio.fechar(com_leituras(base, d), d)
    tira = lambda *lados: {"pontos": {p["id"]: {"incluir": False} for p in dados["pontos"] if p["lado"] in lados}}               # noqa: E731
    assert relatorio.com_edicoes(dados)["textos"]["plano_equipe"] and relatorio.com_edicoes(dados)["textos"]["plano_lawchat"]
    assert relatorio.com_edicoes(dados, tira("equipe", "supervisao"))["textos"]["plano_equipe"] == []
    assert relatorio.com_edicoes(dados, tira("ia"))["textos"]["plano_lawchat"] == []


def test_so_a_falta_de_contato_se_junta_ao_ponto_medido():
    assert "tom_da_mensagem" not in pontos.FALTOU_PESSOA and "outro_beneficio" not in pontos.FALTOU_PESSOA
    assert pontos.FALTOU_PESSOA <= set(pontos.TIPOS)


def test_aviso_da_ia_nao_e_termo_proibido():
    base, d = montada()
    texto = {"funcionou": "O aviso da IA chegou na hora.", "travou": "", "proximo": "Olhar só da IA o que falta."}
    base["sintese"] = {"resumo": texto, "grupos": [], "bons": [], "plano_equipe": [], "plano_lawchat": []}
    r = relatorio.com_edicoes(relatorio.fechar(base, d))
    assert r["textos"]["resumo"]["funcionou"] == texto["funcionou"] and r["textos"]["resumo"]["proximo"] != texto["proximo"]


def test_sintese_com_numero_inventado_ou_termo_interno_nao_entra():
    base, d = montada()
    base["sintese"] = {"resumo": {"funcionou": "A semana teve 5 contratos, com a equipe e a IA juntas.", "travou": "Foram 87 leads sem resposta.", "proximo": "Rever o follow-up de quem parou."},
                       "grupos": [{"tipo": "contrato_sem_contato", "explica": "Quem recebeu o contrato já disse sim e só precisa de um empurrão.", "fazer": "Ligar no mesmo dia."}],
                       "bons": [], "plano_equipe": [], "plano_lawchat": []}
    r = relatorio.com_edicoes(relatorio.fechar(base, d))
    assert r["textos"]["resumo"]["funcionou"].startswith("A semana teve 5") and "87" not in r["textos"]["resumo"]["travou"] and "follow" not in r["textos"]["resumo"]["proximo"]
    assert len(r["textos_recusados"]) == 2 and r["textos"]["grupos"]["contrato_sem_contato"]["fazer"] == "Ligar no mesmo dia."


def test_guarda_e_abre_a_conversa_igual():
    c = conversa(falas=CHAT, contrato=(5, None), chamados=[(3, "pediu_humano", True)], marcas=["engano"], perfil=2)
    v = de_json(json.loads(json.dumps(para_json(c))))
    assert v.msgs == c.msgs and v.contrato == c.contrato and v.chamados == c.chamados and v.marcas == c.marcas and v.linha["em_n2"] == c.linha["em_n2"]


# ------------------------------------------------------------------ leitura pelo servidor, com leitor falso
class Leitor:
    modelo = "falso"

    def __init__(self, usd=0.1, erro=None):
        self.custo, self.usd, self.erro, self.lidos = {"usd": 0.0}, usd, erro, []

    async def ler(self, texto):
        self.custo["usd"] += self.usd
        self.lidos.append(texto)
        if self.erro:
            raise self.erro
        ids = [x.split(" ")[1] for x in texto.splitlines() if x.startswith("### ")]
        return {"conversas": [{"id": i, "resumo": "Resumo.", "motivo": "sumiu", "medidos": [], "pontos": [ponto_bruto()], "bons": [], "assinou": False,
                               "retorno": {"prioridade": "nenhuma", "motivo": "", "mensagem": ""}} for i in ids]}

    async def conferir(self, texto):
        import re
        return {"pontos": [{"id": k, "fica": True, "peso": "medio", "por_que": "Certo.", "o_que_houve": "", "o_que_fazer": ""} for k in re.findall(r"PONTO (C\d+-P\d+)", texto)]}

    async def escrever(self, _texto):
        return {"resumo": {"funcionou": "A semana teve 5 contratos assinados.", "travou": "", "proximo": ""}, "grupos": [], "bons": [], "plano_equipe": [], "plano_lawchat": []}


def test_leitura_pelo_servidor_do_comeco_ao_fim_e_retoma_sem_ler_de_novo():
    base, d = montada()
    guardados, leitor = [], Leitor()

    async def guardar(b):
        guardados.append(len(b["leituras"]))
    asyncio.run(relatorio.ler_conversas(d, base, leitor, guardar=guardar))
    assert base["leitura"]["situacao"] == "lida" and base["leitura"]["lidas"] == 3 and base["sintese"] and guardados[-1] == 3
    assert all(l["conferida"] for l in base["leituras"].values()) and base["leitura"]["custo"]["usd"] == pytest.approx(0.1)
    del base["leituras"]["cccccccc-3"]                                      # parou antes da última: só ela é lida de novo
    leitor = Leitor()
    asyncio.run(relatorio.ler_conversas(d, base, leitor))
    assert len(leitor.lidos) == 1 and leitor.lidos[0].count("### ") == 1 and base["leitura"]["lidas"] == 3


def test_teto_de_gasto_e_chave_recusada_param_a_leitura(monkeypatch):
    monkeypatch.setenv("AGENTESIA_RELATORIO_TETO_USD", "0.05")
    base, d = montada()
    asyncio.run(relatorio.ler_conversas(d, base, Leitor(usd=0.1)))
    assert base["leitura"]["motivo"] == "teto_de_gasto" and base["leitura"]["situacao"] == "parcial" and base["sintese"] is None
    assert any(p["peso"] != "baixo" for l in base["leituras"].values() for p in l["pontos"])      # o que foi pago continua guardado
    assert not any(p["origem"] == "leitura" and p["incluir"] for p in relatorio.fechar(base, d)["pontos"])          # ninguém conferiu: não entra
    monkeypatch.delenv("AGENTESIA_RELATORIO_TETO_USD")                      # continuar depois do teto: confere sem ler de novo e soma o gasto
    leitor = Leitor(usd=0.1)
    asyncio.run(relatorio.ler_conversas(d, base, leitor))
    assert leitor.lidos == [] and base["leitura"]["situacao"] == "lida" and base["leitura"]["custo"]["usd"] == pytest.approx(0.1)
    assert any(p["origem"] == "leitura" for p in relatorio.fechar(base, d)["pontos"])
    base, d = montada()
    asyncio.run(relatorio.ler_conversas(d, base, Leitor(erro=leitura.ErroLeitura("sem_credito", parar=True))))
    assert base["leitura"]["situacao"] == "sem_leitura" and base["leitura"]["motivo"] == "sem_credito"
    assert relatorio.fechar(base, d)["pontos"]                                # o relatório sai do mesmo jeito


def test_o_teto_segura_os_lotes_seguintes_mesmo_com_chamada_que_deu_errado(monkeypatch):
    monkeypatch.setenv("AGENTESIA_RELATORIO_TETO_USD", "0.25")
    monkeypatch.setattr(relatorio, "EM_PARALELO", 1)
    base, d = montada()
    lote = lambda i: {"texto": f"lote {i}", "ids": {}}                                                       # noqa: E731
    plano = relatorio.preparar(d, base)
    monkeypatch.setattr(relatorio, "preparar", lambda _d, _b: plano | {"lotes": [lote(i) for i in range(20)]})
    leitor = Leitor(erro=leitura.ErroLeitura("saida_invalida"))
    asyncio.run(relatorio.ler_conversas(d, base, leitor))
    assert len(leitor.lidos) == 3 and base["leitura"]["motivo"] == "teto_de_gasto"


def test_retorno_de_quem_ja_assinou_ou_voltou_a_falar_nao_entra_na_lista():
    base, d = montada()
    com_leituras(base, d)
    for c in d.conversas:
        base["leituras"][c.id]["ate"] = c.msgs[-1].em.isoformat()
    assert all(r["incluir"] for r in relatorio.fechar(base, d)["retornos"])
    base["leituras"]["aaaaaaaa-1"]["ate"] = d.conversas[0].msgs[0].em.isoformat()             # a conversa andou depois da leitura
    d.conversas[2].linha["assinado_em"] = AGORA
    por = {r["lead"][0]: r["incluir"] for r in relatorio.fechar(base, d)["retornos"]}
    assert por["a"] is False and por["b"] is True and "c" not in por


# ------------------------------------------------------------------ o PDF
def test_pdf_tem_os_casos_e_nada_interno():
    pytest.importorskip("typst")
    from pypdf import PdfReader

    from app.gestao import atendimento_pdf
    base, d = montada()
    dados = relatorio.fechar(com_leituras(base, d), d)
    texto = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(atendimento_pdf.desenhar(dados))).pages)
    corrido = " ".join(texto.split())
    for tem in ("Modelo Advocacia", "Ana Modelo", "14/12", "Em que ano foi o acidente?", "Nota por pilar", "Termômetro de resultados", "Funil de avanço", "Distribuição por etapa", "O que fazer"):
        assert tem in corrido, tem
    for nao in ("Onde a equipe pode ganhar", "Onde a IA pode melhorar", "US$", "custo", "SDR", "closer", "follow-up", "Helena", "98888", "Carla Modelo não"):
        assert nao.lower() not in corrido.lower(), nao
    sem = atendimento_pdf.desenhar(dados | {"edicoes": {"pontos": {p["id"]: {"incluir": False} for p in dados["pontos"] if p["lado"] == "ia"}}})
    assert "Atendimento 01" in corrido and "Em que ano foi o acidente?" in corrido
    assert "Em que ano foi o acidente?" not in " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(sem)).pages).split())


def test_texto_do_pdf_sem_quadradinho_e_sem_quebra_feia():
    from app.gestao import atendimento_pdf as pdf
    assert pdf._t("𝓐𝓷𝓪 😀 \u0e01") == "Ana 😀" and pdf._t("linha\num\tdois") == "linha um dois"
    assert pdf._t("em até 1 hora, 22/12 às 9h43") == "em até 1\u00a0hora, 22/12 às\u00a09h43" and pdf._t("auxílio-acidente") == "auxílio\u2011acidente"
    assert "\u2011" not in pdf._t("https://exemplo.com/a-b")


def test_baloes_na_ordem_da_conversa_e_so_com_o_que_diz_algo():
    from app.gestao import atendimento_pdf as pdf
    f = lambda autor, texto, minuto: {"autor": autor, "texto": texto, "tipo": "texto", "quando": "14/12 às 9h", "em": (SEG + timedelta(minutes=minuto)).isoformat()}  # noqa: E731
    saida = pdf._baloes([f("ia", "Em que ano foi?", 5), f("lead", "Caí em 2022", 1), f("lead", "[senha]", 2), f("lead", "[áudio sem transcrição]", 9)])
    assert [b["texto"] for b in saida] == ["Caí em 2022", "Em que ano foi?", "Mandou um áudio"]


def test_funil_explica_quem_assinou_depois_do_periodo():
    from app.gestao import atendimento_pdf as pdf
    base, d = montada()
    dados = relatorio.fechar(base, d)
    assert "depois de" not in pdf.visao(dados)["numeros"]["funil_sub"]
    funil = [*NUMEROS["funil"][:-1], {"nome": "Assinaram", "n": 6, "pct": 15.0}]
    assert pdf.visao(dados | {"numeros": NUMEROS | {"funil": funil}})["numeros"]["funil_sub"].endswith("2 assinaram depois de 18/12, e a receita projetada não conta esses contratos.")


def test_foto_e_assunto_intimo_nao_vao_escritos_para_o_pdf():
    """Achado no relatório do Fernando (28/12): a descrição da foto do CPF e o relato de internação saíram por inteiro no balão."""
    from app.gestao import atendimento_pdf as ap
    fala = lambda texto, tipo="texto", autor="lead": {"autor": autor, "tipo": tipo, "texto": texto, "em": "2026-12-19T15:37", "quando": "19/12 às 12h37"}          # noqa: E731
    foto = ap._baloes([fala("A imagem é um comprovante de CPF em nome de Ana Modelo", "imagem")])
    assert [b["texto"] for b in foto] == ["Mandou uma imagem"] and foto[0]["arquivo"]
    assert ap._baloes([fala("Já tive problema com drogas e fui preso")]) == []
    assert ap._baloes([fala("Estou com a mão presa e trabalho em casa")])[0]["texto"].startswith("Estou com a mão")


# ------------------------------------------------------------------ o sumário executivo (28/12, desenho da auditoria antiga)
def test_sumario_receita_quadro_e_notas():
    from app.gestao import atendimento_pdf as pdf
    from app.gestao import atendimento_sumario as sumario
    base, d = montada()
    d.config["tickets"] = {"Auxílio-Acidente": 20000.0}
    d.conversas.append(conversa("dddddddd-4", nome="Davi Modelo", etapa="assinado", perfil=10, assinou=60, contrato=(20, 60), falas=CHAT))
    dados = relatorio.fechar(com_leituras(base, d), d)
    r = dados["receita"]
    assert (r["contratos"], r["valor"], r["abertos"], r["valor_aberto"]) == (1, 20000, 1, 20000)
    assert sum(c["n"] for c in dados["quadro"]) == len(d.conversas)                                       # cada lead numa etapa só
    assert sum(len(x["leads"]) for x in dados["situacao"]) == len(dados["leituras"])
    v = pdf.visao(dados)["sumario"]
    assert v["receita"]["cifra"] == "20" and v["receita"]["lados"][1]["valor"] == "R$ 8 a 12 mil"
    notas = {p["nome"]: p["nota"] for p in sumario.pilares(dados)}
    assert notas["Resposta da equipe"] == 7.1 and notas["Leads que conversaram"] == 7.8 and "Atendimento da IA" not in notas       # três lidas não bastam
    assert [i["faixa"] for i in sumario.termometro(NUMEROS)["itens"]][0] in sumario.FAIXAS


def test_sem_ticket_ou_relatorio_antigo_o_pdf_sai_sem_a_receita():
    """Relatório gravado antes do sumário não tem quadro, situação nem receita: abre assim mesmo."""
    from app.gestao import atendimento_pdf as pdf
    base, d = montada()
    dados = relatorio.fechar(base, d)
    assert dados["receita"] is None and pdf.visao(dados)["sumario"]["receita"] is None
    velho = {k: v for k, v in dados.items() if k not in ("quadro", "situacao", "receita")}
    assert pdf.desenhar(velho)[:4] == b"%PDF"


@pytest.mark.parametrize("valor,visto", [(60000, "R$ 60 mil"), (1_200_000, "R$ 1,2 milhão"), (2_000_000, "R$ 2 milhões"), (900, "R$ 900")])
def test_dinheiro_curto(valor, visto):
    from app.gestao import atendimento_pdf as pdf
    assert pdf._reais(valor) == visto


def test_janela_do_chat_marca_a_prova_e_mostra_o_que_veio_antes():
    from app.gestao import atendimento_pdf as pdf
    c = conversa("eeeeeeee-5", falas=[(0, "ia", "Entendeu os honorários?"), (1, "lead", "sim"), (2, "ia", "Posso abrir a ficha?"), (3, "lead", "ok")])
    p = {"lado": "equipe", "falas": relatorio._falas(c, ["eeeeeeee-5-m4"]), "antes": relatorio._antes(c, ["eeeeeeee-5-m4"])}
    baloes = pdf._baloes([*p["falas"], *p["antes"]], prova=pdf._prova(p))
    assert [b["texto"] for b in baloes] == ["Entendeu os honorários?", "sim", "Posso abrir a ficha?", "ok"]
    assert [b["prova"] for b in baloes] == [False, False, False, True] and baloes[0]["dia"] == "14 de dezembro" and baloes[1]["dia"] == ""
