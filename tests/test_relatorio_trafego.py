"""Relatório de tráfego pago: as contas, os textos por regra, a conferência e o desenho (app/relatorio_pdf/trafego), sem banco.

Os leads são inventados aqui. A parte que usa as tabelas, a fila, as rotas e o envio está em test_relatorio_pdf.py.
"""

import copy
import json
import random
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import pytest

from app.relatorio_pdf import visual
from app.relatorio_pdf.trafego import calculo, conferencia, criativos, desenho, ideias, motivos, oab, regras

BRASILIA = timezone(timedelta(hours=-3))
DE, ATE = date(2026, 12, 19), date(2026, 12, 25)                    # sábado a sexta
AGORA = datetime(2026, 12, 26, 9, 0, tzinfo=BRASILIA)
FRASES = json.loads((Path(__file__).parent / "frases_oab.json").read_text(encoding="utf-8"))
MOTO = ("Sofreu acidente de moto?", "Entenda o que a lei prevê para quem ficou com limitação depois de um acidente de moto.")
DEDO = ("Perda de dedo no trabalho", "Lesão na mão e trabalho manual: veja o que a perícia observa.")
FUTEBOL = ("Machucou jogando futebol", "Acidente fora do trabalho também conta? Veja a regra.")


def lead(n=0, anuncio="111", titulo=MOTO[0], texto=MOTO[1], dia=0, hora=10, resp=3, nivel=1, desq=False, motivo=None, assinou_h=None, contrato=False, **mais):
    criado = datetime(2026, 12, 19, hora, n % 60, tzinfo=BRASILIA) + timedelta(days=dia)
    origem = {"origem": "anuncio", "id_anuncio": anuncio, "titulo": titulo, "conteudo": texto, "url": f"https://www.instagram.com/p/{anuncio}/"}
    return {"id": f"{anuncio}-{dia}-{n}", "criado_em": criado, "origem": origem | mais.pop("origem", {}), "plataforma": "instagram", "nivel": 4 if assinou_h else nivel,
            "analise": False, "desq": desq, "assinado_em": criado + timedelta(hours=assinou_h) if assinou_h else None,
            "em_n4": criado + timedelta(hours=1) if assinou_h or contrato else None, "estado": "desqualificado" if desq else "conversando", "motivo_estado": motivo,
            "motivo_texto": None, "resp": resp, "ultima_em": criado + timedelta(minutes=20), "resposta_s": 25.0, "produto": "Auxílio-Acidente", "uf": "MG", "fatos": {}} | mais


def semana(moto=(40, 12, 5), dedo=(40, 14, 0), futebol=(40, 1, 0)):
    """Três anúncios: (leads, com perfil, contratos) de cada um."""
    saida = []
    for (titulo, texto), anuncio, (n, q, k) in ((MOTO, "111", moto), (DEDO, "222", dedo), (FUTEBOL, "333", futebol)):
        for i in range(n):
            perfil = i < q
            saida.append(lead(i, anuncio, titulo, texto, dia=i % 7, hora=8 + i % 12, nivel=2 if perfil else 1, assinou_h=20 if i < k else None,
                              resp=0 if not perfil and i % 3 == 0 else 4, desq=not perfil and i % 3 == 1, motivo="sem_sequela" if not perfil and i % 3 == 1 else None))
    return saida


def montar(leads, **k):
    return calculo.montar(leads, DE, ATE, AGORA, "Escritório Exemplo", **k)


def por_id(d, anuncio):
    return next(c for c in d["criativos"] if anuncio in c["ids"])


# ------------------------------------------------------------------ as contas
def test_total_conta_so_lead_de_anuncio_do_periodo():
    leads = semana()
    leads += [lead(1, dia=-1), lead(2, dia=7), lead(3, origem={"origem": "organico"}), lead(4, origem={"origem": "quiz", "fonte": "inlead"})]
    d = montar(leads)
    assert d["total"]["leads"] == 120 and d["total"]["qualificados"] == 27 and d["total"]["contratos"] == 5
    assert d["total"]["conversao"] == 4.2 and d["dias"] == 7 and len(d["serie"]) == 7
    assert d["todos"] == {"leads": 122, "antes": None, "quiz": 1, "sem_anuncio": 1}
    assert d["cobertura_pct"] == 99.2                               # o quiz fica fora da conta de quantos têm anúncio
    # os grupos de motivo fecham com o total, e cada recorte também
    assert sum(d["total"]["grupos"].values()) == 120
    for recorte in ("criativos", "ganchos", "plataformas", "faixas", "estados", "produtos", "serie"):
        assert sum(x["leads"] for x in d[recorte]) == 120, recorte
        assert sum(x["contratos"] for x in d[recorte]) == 5, recorte


def test_nada_de_pessoa_sai_nos_dados():
    escrito = json.dumps(montar([lead(1, nome="Maria da Silva", tel="31999998888", ultima_msg="meu cpf é 123.456.789-09")] + semana()), ensure_ascii=False)
    assert "Maria" not in escrito and "99999" not in escrito and "123.456" not in escrito


def test_contrato_assinado_no_periodo_de_lead_antigo_entra_so_na_linha_do_painel():
    antigo = lead(1, dia=-10, assinou_h=24 * 12)
    d = montar(semana() + [antigo])
    assert d["total"]["contratos"] == 5
    assert d["assinados_periodo"] == {"total": 6, "do_periodo": 5, "de_antes": 1, "outras_origens": 0}


def test_mesmo_criativo_em_varios_anuncios_vira_um():
    leads = [lead(i, str(i % 3)) for i in range(30)] + [lead(i, "9", *DEDO) for i in range(5)] + [lead(i, "8", *FUTEBOL) for i in range(5)]
    d = montar(leads)
    assert [(c["leads"], c["anuncios"]) for c in d["criativos"]][0] == (30, 3) and d["n_anuncios"] == 5
    # o texto às vezes não chega (varia com o aparelho): o lead continua no criativo dele
    leads[0]["origem"]["conteudo"] = None
    assert por_id(montar(leads), "0")["leads"] == 30


def test_anuncio_sem_texto_se_separa_pela_imagem():
    leads = [lead(i, str(i % 4), "Converse conosco", None) for i in range(40)]
    d = montar(leads)
    assert len(d["criativos"]) == 4 and {c["nome"] for c in d["criativos"]} == {"Anúncio só com vídeo ou imagem"} | {
        f"Anúncio só com vídeo ou imagem (versão {n})" for n in (2, 3, 4)}
    # três dos quatro anúncios usam o mesmo vídeo: para o Meta é um criativo só
    d = montar(leads, impressoes={"0": "a", "1": "a", "2": "a", "3": "b"})
    assert sorted(c["leads"] for c in d["criativos"]) == [10, 30]


def test_nome_do_anuncio_sem_emoji_e_versao_no_menor():
    assert calculo.nome_do_anuncio("🏍️ *Sofreu acidente de moto?* 👇", None) == "Sofreu acidente de moto?"
    assert calculo.nome_do_anuncio("Converse conosco", "👉 Machucou em casa? Veja a regra.") == "Machucou em casa?"
    assert calculo.nome_do_anuncio("Ficou com limitação depois do acidente? Fale com um advogado", "Texto.") == "Ficou com limitação depois do acidente?"
    assert calculo.nome_do_anuncio("Silva e Souza Advogados", None) == "Anúncio só com vídeo ou imagem"
    longo = "A utilização de pino ou placa após acidente pode indicar limitação. " + "O INSS avalia cada pedido. " * 4
    assert calculo.nome_do_anuncio(longo, None) == "A utilização de pino ou placa após acidente pode indicar limitação"
    assert calculo.texto_do_anuncio(longo, None).startswith("A utilização") and calculo.texto_do_anuncio("Converse conosco", None) == ""
    leads = [lead(i, "1", "Acidente de moto", "Texto um, com regra.") for i in range(20)] + [lead(i, "2", "Acidente de moto", "Texto dois, com exemplo.") for i in range(9)]
    leads += [lead(i, "3", *DEDO) for i in range(5)]
    d = montar(leads)
    assert por_id(d, "1")["nome"] == "Acidente de moto" and por_id(d, "2")["nome"] == "Acidente de moto (versão 2)"
    assert calculo.curto("Um nome de anúncio muito comprido que não cabe no cartão (versão 2)", 40).endswith("… (versão 2)")


def test_semana_fechada_vai_de_sabado_a_sexta():
    assert calculo.ultima_semana_fechada(date(2026, 12, 26)) == (DE, ATE)          # sábado de manhã: a que acabou ontem
    assert calculo.ultima_semana_fechada(date(2026, 12, 25)) == (date(2026, 12, 12), date(2026, 12, 18))   # a sexta ainda não acabou
    assert calculo.ultima_semana_fechada(date(2026, 12, 30)) == (DE, ATE)
    ini, fim = calculo.limites(DE, ATE)
    assert ini.isoformat() == "2026-12-19T00:00:00-03:00" and fim.isoformat() == "2026-12-26T00:00:00-03:00"


def test_periodo_anterior_conta_o_contrato_na_mesma_idade():
    """A semana anterior teve 7 dias a mais para assinar: só entra o que já tinha assinado na mesma altura."""
    antes = [lead(i, dia=-7 + i % 7, assinou_h=5 if i < 2 else 24 * 9 if i < 5 else None) for i in range(35)]
    d = montar(semana() + antes)
    assert d["anterior"]["leads"] == 35 and d["anterior"]["contratos"] == 2 and d["anterior"]["contratos_hoje"] == 5
    # conta que só começou a receber lead no meio da semana anterior não serve de comparação
    assert montar(semana() + [lead(i, dia=-2 + i % 2) for i in range(20)])["anterior"] is None


def test_costume_do_cliente_precisa_de_tres_semanas_completas():
    antigas = [lead(i, dia=-7 * j + i % 7, assinou_h=5 if i < 3 else None) for j in range(1, 5) for i in range(28)]
    d = montar(semana() + antigas)
    assert len(d["costume"]["blocos"]) == 4 and d["costume"]["contratos"] == 3 and d["costume"]["normal"] == [1, 5]
    assert montar(semana() + [l for l in antigas if l["criado_em"].date() >= date(2026, 12, 5)])["costume"] is None


# ------------------------------------------------------------------ a régua do criativo
def test_situacao_de_cada_anuncio():
    d = montar(semana())
    assert {a: por_id(d, a)["situacao"] for a in ("111", "222", "333")} == {"111": "resultado", "222": "promissor", "333": "sem_retorno"}
    # com pouco volume ninguém é elogiado nem condenado, mas o contrato aparece como o fato que é
    d = montar(semana((8, 2, 1), (8, 0, 0), (8, 0, 0)))
    assert por_id(d, "111")["situacao"] == "trouxe" and {por_id(d, a)["situacao"] for a in ("222", "333")} == {"observar"}


def test_regua_nao_premia_sorte():
    """Relatórios simulados (docstring de calculo.py): 13 anúncios IGUAIS quase nunca viram elogio ou condenação; o que rende o
    dobro é reconhecido, e o ruim é pego."""
    chance = calculo.chance_maior
    calculo.chance_maior = lru_cache(maxsize=None)(chance)
    try:
        volumes, n = [107, 62, 35, 33, 31, 25, 23, 20, 18, 11, 10, 10, 10], 40
        igual, bom, ruim = (.60, .17, .039), (.75, .34, .078), (.40, .05, .01)
        sorteio, sorte, azar, achou, pegou = random.Random(7), 0, 0, 0, 0
        for mundo in ("iguais", "um bom e um ruim"):
            for _ in range(n):
                ads = []
                for i, v in enumerate(volumes):
                    conversa, perfil, contrato = igual if mundo == "iguais" else {2: bom, 3: ruim}.get(i, igual)
                    u = [sorteio.random() for _ in range(v * 4)]
                    ads.append({"leads": v * 4, "conversaram": sum(x < conversa for x in u), "qualificados": sum(x < perfil for x in u), "contratos": sum(x < contrato for x in u)})
                soma = {k: sum(a[k] for a in ads) for k in ads[0]}
                vistos = [calculo.situacao(a, {k: soma[k] - a[k] for k in soma}) for a in ads]
                if mundo == "iguais":
                    sorte, azar = sorte + ("resultado" in vistos), azar + ("sem_retorno" in vistos)
                else:
                    achou, pegou = achou + (vistos[2] == "resultado"), pegou + (vistos[3] == "sem_retorno")
        assert sorte <= 0.25 * n and azar <= 0.2 * n, (sorte, azar)
        assert achou >= 0.9 * n and pegou >= 0.7 * n, (achou, pegou)
    finally:
        calculo.chance_maior = chance


def test_conta_inteira_sem_contrato_nao_vira_elogio():
    d = montar(semana((130, 20, 1), (120, 18, 1), (40, 6, 0)))
    assert por_id(d, "111")["situacao"] == "sem_retorno" and "resultado" not in {c["situacao"] for c in d["criativos"]}


def test_cartoes_cabem_nas_paginas():
    def c(n, situacao):
        return {"chave": str(n), "leads": 50 - n, "situacao": situacao}
    avancaram, parados, poucos = calculo.cartoes([c(n, "trouxe") for n in range(12)] + [c(n, "sem_retorno") for n in range(20, 27)] + [c(30, "observar")])
    assert len(avancaram) == 4 and [x["chave"] for x in parados] == ["20", "21", "22"] and poucos == []
    assert len(calculo.cartoes([c(n, "trouxe") for n in range(12)])[0]) == 7
    assert [x["chave"] for x in calculo.cartoes([c(n, "observar") for n in range(5)])[2]] == ["0", "1", "2"]


# ------------------------------------------------------------------ por que não virou contrato
def test_motivos_do_lead():
    def m(recente=False, **k):
        return motivos.motivo(lead(**k), recente)
    assert m(assinou_h=3) == "assinou" and m(resp=0) == "so_abriu"
    assert m(contrato=True, nivel=4) == "contrato_enviado"
    assert motivos.MOTIVOS[m(desq=True, motivo="sem_sequela")][1] == "fora"
    assert motivos.MOTIVOS[m(resp=5, recente=True)][1] == "andamento"


# ------------------------------------------------------------------ textos por regra + conferência
CENARIOS = {
    "três anúncios com volume": semana(),
    "ninguém assinou": semana((40, 0, 0), (40, 0, 0), (40, 0, 0)),
    "um lead só": [lead(1)],
    "um anúncio só": [lead(i, dia=i % 7, assinou_h=9 if i < 3 else None) for i in range(45)],
    "conta grande sem contrato": semana((130, 20, 1), (120, 18, 1), (90, 6, 0)),
    "anúncio com valor na frase": [lead(i, "5", "Receba até R$ 90 mil do INSS", "O INSS pode te dever até R$ 90 mil de atrasados.", dia=i % 7, assinou_h=9 if i < 2 else None) for i in range(30)] + semana(),
}


@pytest.mark.parametrize("nome", CENARIOS)
def test_textos_por_regra_passam_na_propria_conferencia(nome):
    d = json.loads(json.dumps(montar(CENARIOS[nome])))              # como volta do banco
    a = regras.analisar(d)
    r = conferencia.conferir(d, a)
    assert r["problemas"] == [], nome
    assert 4 <= len(a["ajustes"]) <= 6 and a["por"] == "regras"
    donos = [x["quem"] for x in a["ajustes"]]
    assert max(map(donos.count, donos)) <= regras.MAX_POR_PESSOA
    assert {c["chave"] for grupo in calculo.cartoes(d["criativos"]) for c in grupo} <= set(a["criativos"])
    escrito = json.dumps(a, ensure_ascii=False)
    assert not re.search(r"\bNone\b|\bnan\b|\{|\}\}|  ", re.sub(r'[{}\[\]":,]', "", escrito).replace("  ", " ")), nome
    # sem o gasto na mão, ninguém escreve que é caro, barato ou para pôr mais verba
    assert not re.search(r"\bcar[oa]s?\b|barat|desperd|aumente a verba|garantid", escrito, re.I), nome


def test_conferencia_barra_o_que_nao_pode_ir_ao_cliente():
    d = json.loads(json.dumps(montar(semana())))
    boa = regras.analisar(d)

    def problemas(mudar):
        a = copy.deepcopy(boa)
        mudar(a)
        return " | ".join(conferencia.conferir(d, a)["problemas"])
    chave = d["criativos"][0]["chave"]
    inventada = next(n for n in range(30, 100) if float(n) not in conferencia.permitidos(d).pct)
    casos = [
        (lambda a: a["resumo"].update(funcionou=f"O anúncio da moto trouxe {inventada}% dos leads."), f"{inventada}% não é a porcentagem"),
        (lambda a: a["resumo"].update(funcionou="Dos leads, 35% conversaram."), "35% não é a porcentagem de quem conversou"),       # 35% existe, mas é de outra etapa
        (lambda a: a["resumo"].update(funcionou="O anúncio da moto fechou 9 contratos."), "nenhum recorte tem esse número de contratos"),
        (lambda a: a["resumo"].update(funcionou="O anúncio da moto fechou 5 contratos em 14 leads."), "não bate com nenhum recorte"),
        (lambda a: a["resumo"].update(travou="O CPL de R$ 12 subiu."), "conta do Meta não está conectada"),
        (lambda a: a["resumo"].update(travou="O público está saturado."), "só dá para dizer com a conta do Meta"),
        (lambda a: a["leads"]["achados"].append("Ligar para o lead no 27 99999-1234."), "dado de pessoa"),
        (lambda a: a["novos_criativos"][0].update(gancho="Receba até R$ 90 mil do INSS, garantido!"), "em anúncio de advogado"),
        (lambda a: a.update(ajustes=a["ajustes"][:3]), "precisa de 4 a 6"),
        (lambda a: a["ajustes"].__setitem__(1, copy.deepcopy(a["ajustes"][0])), "repete outro ajuste"),
        (lambda a: a["criativos"].pop(chave), "falta analisar"),
        (lambda a: a["criativos"].update(inventado={"por_que": "x", "fazer": "y"}), "não existe nos dados"),
        (lambda a: a["criativos"][chave].update(fazer="x" * 400), "cabem 220"),
        (lambda a: a.update(retrospectiva=[{"ajuste": "Trocar a mensagem", "situacao": "talvez", "texto": "Sem como ver."}]), "retrospectiva[0].situacao"),
        (lambda a: a.update(resumo=None), "resumo: não é um objeto"),
    ]
    for mudar, esperado in casos:
        assert esperado in problemas(mudar), esperado
    assert conferencia.conferir(d, "texto solto")["problemas"] and conferencia.conferir(d, {})["problemas"]
    # número de outro criativo também não passa: cada texto fala do seu
    futebol = next(c for c in d["criativos"] if "333" in c["ids"])
    assert "14" in problemas(lambda a: a["criativos"][futebol["chave"]].update(por_que="14 dos 40 leads são qualificados."))


def test_textos_com_numero_certo_passam():
    d = json.loads(json.dumps(montar(semana())))
    a = regras.analisar(d)
    for certo in ("O anúncio da moto fechou 5 contratos em 40 leads.", "Dos 120 leads, 27 tinham o perfil.", "De cada 100 leads, 4 viraram contrato, contra 13 no da moto.",
                  "Grave 2 versões de 30 segundos e espere 7 dias. Em 3 semanas dá para comparar.", "30% tinham o perfil no da moto.", "Só 5 dos 27 com perfil assinaram."):
        a["resumo"]["funcionou"] = certo
        assert conferencia.conferir(d, a)["problemas"] == [], certo
    # o que a equipe confirma na tela deixa de barrar; só número se confirma
    a["resumo"]["funcionou"] = "O escritório fechou 9 contratos por telefone."
    r = conferencia.conferir(d, a)
    assert r["problemas"] == r["numeros"] != []
    assert conferencia.conferir(d, a | {"confirmado": r["numeros"]})["problemas"] == []
    a["resumo"]["funcionou"] = "Receba do INSS, garantido! Ligue 27 99999-1234."
    assert conferencia.conferir(d, a | {"confirmado": conferencia.conferir(d, a)["problemas"]})["problemas"]


def test_investimento_libera_o_custo_e_so_o_dele():
    d = montar(semana()) | {"investimento": 1500.0}
    a = regras.analisar(d)
    a["resumo"]["funcionou"] = "Custo por contrato de R$ 300: R$ 1.500 em 5 contratos."
    assert conferencia.conferir(d, a)["problemas"] == []
    a["resumo"]["funcionou"] = "Custo por contrato de R$ 250."
    assert conferencia.conferir(d, a)["problemas"]


# ------------------------------------------------------------------ regras da OAB e do Meta
def test_filtro_da_oab_nas_frases_do_estudo():
    def barra(frase, onde="peca"):
        return any(nivel == oab.BARRA for nivel, *_ in oab.validar(frase, onde))
    assert [f for f in FRASES["barrar"] if not barra(f)] == []
    assert [f for f in FRASES["conferir"] if barra(f) or not oab.validar(f)] == []           # viram aviso, não barram
    assert [f for f, onde in FRASES["barrar_meta"] if not barra(f, onde)] == []
    assert [f for f in FRASES["passar"] if barra(f)] == []
    assert [f for f, onde in FRASES["passar_meta"] if barra(f, onde)] == []


def test_ideias_de_anuncio_passam_no_filtro():
    todas = dict(ideias.IDEIAS) | {"profissão": ideias.profissao("Construção civil", "Pedreiro, servente ou pintor")}
    for nome, i in todas.items():
        achados = [x for campo in ("gancho", "mensagem") for x in oab.validar(i[campo])]
        achados += [x for passo in i["roteiro"] for x in oab.validar(passo) + oab.validar(passo, "imagem")]
        assert [x for x in achados if x[0] == oab.BARRA] == [], nome


# ------------------------------------------------------------------ imagem dos criativos
INSTAGRAM = ('<div data-media-type="GraphVideo"><img class="EmbeddedMediaImage" alt="x" src="https://scontent.cdninstagram.com/v/t51/a.jpg?stp=1&amp;oh=2"></div>'
             '<script>{"video_url\\":\\"https:\\\\/\\\\/scontent.cdninstagram.com\\\\/v\\\\/b.mp4\\",\\"video_duration\\": 31.54}</script>')


def test_le_a_incorporacao_do_instagram():
    a = criativos.ler_instagram(INSTAGRAM)
    assert a.imagem == "https://scontent.cdninstagram.com/v/t51/a.jpg?stp=1&oh=2" and a.formato == "video" and a.duracao_s == 31.5
    assert criativos.ler_instagram("<html>Este post não está mais disponível</html>") is None


# ------------------------------------------------------------------ o desenho
def test_desenho_e_a_mesma_pagina_na_previa_e_no_pdf():
    d = json.loads(json.dumps(montar(semana())))
    a = regras.analisar(d)
    pdf, tela = desenho.desenhar(d, a, {}, False), desenho.desenhar(d, a, {}, True)
    for pagina in (pdf, tela):
        assert "Escritório Exemplo" in pagina and "19/12" in pagina and "O advogado aprova antes de publicar" in pagina
        assert "http://" not in pagina.replace("http://www.w3.org", "") and 'src="http' not in pagina       # nada de fora: fonte e imagem embutidas
        assert not re.search(r"[\U0001F000-\U0001FAFF\u2190-\u21FF]", pagina)
        assert not re.search(r">\s*(None|nan|undefined)\s*<", pagina)
    assert len(tela) > len(pdf)
    ultima = pdf.rsplit('class="pg', 1)[1]
    assert all(visual.e(x["acao"]) in ultima for x in a["ajustes"])                # os ajustes fecham o relatório


def test_desenho_escapa_o_texto_do_anuncio():
    d = montar([lead(i, "7", "Acidente <script>alert(1)</script> na obra", "Regra <b>da lei</b> sobre acidente.") for i in range(20)] + semana())
    pagina = desenho.desenhar(d, regras.analisar(d), {}, False)
    assert "<script>alert(1)" not in pagina and "&lt;script&gt;" in pagina


def test_anuncio_sem_id_nao_mistura_o_acumulado():
    """Sem id e sem link, dois anúncios diferentes somavam o acumulado um do outro."""
    leads = semana()
    for i, (titulo, n) in enumerate((("Queda de moto no trabalho", 20), ("Pedido negado pelo INSS", 30))):
        for k in range(n + 10):                                 # mais dez de cada, de duas semanas antes
            l = lead(9000 + 100 * i + k, "", titulo, f"Regra explicada: {titulo}.", dia=-14 if k >= n else 0)
            l["origem"].pop("id_anuncio", None), l["origem"].pop("url", None)
            leads.append(l)
    d = montar(leads)
    feitos = {c["leads"]: c["acumulado"]["leads"] for c in d["criativos"] if c["nome"] in ("Queda de moto no trabalho", "Pedido negado pelo INSS")}
    assert feitos == {20: 30, 30: 40}


def test_texto_opcional_que_nao_e_texto_e_recusado():
    d = json.loads(json.dumps(montar(semana())))
    a = regras.analisar(d) | {"mensagem": ["linha 1", "linha 2"]}
    assert any(p.startswith("mensagem:") and "texto" in p for p in conferencia.conferir(d, a)["problemas"])


def test_a_semana_que_mudou_aparece_no_relatorio():
    """Anúncio novo não é condenado, queda de leads vem primeiro e lead sem origem não vira "poucos leads"."""
    antigos = [lead(i, "111", dia=dia, nivel=2 if i < 6 else 1, assinou_h=20 if i < 1 else None) for dia in range(-7, 4) for i in range(12)]
    novo = [lead(i, "999", "Ficou com sequela?", "Texto novo sobre sequela.", dia=3 + i % 3, resp=0) for i in range(60)]
    d = montar(antigos + novo)
    c = por_id(d, "999")
    assert (c["dias_no_ar"], c["estreou"], c["situacao"]) == (4, True, "observar") and d["novidade"]["novos"]["leads"] == 60
    a = regras.analisar(d)
    assert "começo está fraco" in a["criativos"][c["chave"]]["por_que"] and not any("no lugar de" in x["acao"] for x in a["ajustes"])
    assert "estre" in calculo.fatos(d)[0]
    mais_velho = montar(antigos + [l | {"id": f"v{i}", "criado_em": l["criado_em"] - timedelta(days=6)} for i, l in enumerate(novo)] + novo)
    assert por_id(mais_velho, "999")["situacao"] == "sem_retorno"

    d = montar([lead(i, "111", dia=dia, nivel=2 if i < 6 else 1) for dia in range(4) for i in range(20)] + [lead(i, "222", dia=dia) for dia in (4, 5, 6) for i in range(3)])
    a = regras.analisar(d)
    assert (d["queda"]["antes"], d["queda"]["depois"]) == (20, 3) and "caíram" in a["resumo"]["travou"]
    assert a["ajustes"][0]["acao"] == "Ver por que os leads caíram" and "22/12" in a["ajustes"][0]["como"]              # o melhor anúncio parou
    calado = copy.deepcopy(a)
    calado["resumo"], calado["ajustes"] = dict.fromkeys(a["resumo"], "Tudo igual."), a["ajustes"][1:]
    assert any("e nem o resumo nem os ajustes falam disso" in x for x in conferencia.conferir(json.loads(json.dumps(d)), calado)["avisos"])

    d = montar([lead(i, "111", dia=i) for i in range(3)] + [lead(i, "", dia=i % 7, origem={"origem": "direto"}) for i in range(40)])
    a = regras.analisar(d)
    assert a["ajustes"][0]["acao"].startswith("Descobrir de onde vêm") and not any("tão poucos leads" in x["acao"] for x in a["ajustes"])
    assert "Só 3 dos 43 leads" in calculo.fatos(d)[0]


def test_o_cliente_le_qualificado_e_nunca_perfil():
    """Dono, 28/12: "com perfil" soa mal; o relatório diz "qualificado"."""
    for d in (montar(semana()), montar([lead(i, "111", dia=i) for i in range(3)])):
        assert "perfil" not in json.dumps(regras.analisar(d), ensure_ascii=False).lower()
    assert "perfil" not in " ".join(motivos.GRUPOS.values()).lower()
    fonte = (Path(__file__).resolve().parent.parent / "app/relatorio_pdf/trafego/desenho.py").read_text(encoding="utf-8")
    assert "com perfil" not in fonte.lower() and "fora do perfil" not in fonte.lower()
    for d in (montar(semana()), montar([lead(i, "111", dia=i) for i in range(3)])):          # no que converte não se mexe
        assert "OAB" not in json.dumps(regras.analisar(d), ensure_ascii=False)
    assert "OAB" not in re.sub(r"#.*", "", fonte)


def _do_quiz(n, resp=1, nivel=2, assinou=None, **k):
    return [{"resp": resp, "nivel": nivel, "analise": None, "desq": None, "em_n4": None, "assinado_em": assinou, "campanha": None, "anuncio": None, "termo": None, "meio": None, **k} for _ in range(n)]


def test_pagina_do_inlead_so_para_quem_usa():
    """Dono, 28/12: os leads do quiz ganham página própria, só na conta que tem o Inlead."""
    d = montar(semana())
    a = regras.analisar(d)
    assert "Leads do Inlead" not in desenho.desenhar(d, a, {}, False)                   # relatório antigo, sem a chave
    assert calculo.inlead([]) is None and "Leads do Inlead" not in desenho.desenhar(d | {"inlead": None}, a, {}, False)
    quiz = calculo.inlead(_do_quiz(12, anuncio="betim", termo="Instagram_Reels", assinou=AGORA) + _do_quiz(5, resp=0, nivel=0, anuncio="120249660662210208", meio="Facebook_Mobile_Feed ")
                          + _do_quiz(1, campanha="<b>x</b>") + _do_quiz(1))
    assert quiz["total"]["leads"] == 19 and quiz["total"]["contratos"] == 12 and quiz["so_numero"] == 5
    assert [x["nome"] for x in quiz["anuncios"]] == ["betim", "Anúncio de número final 2210208", "<b>x</b>", "Sem identificação"]
    assert {x["nome"] for x in quiz["posicoes"]} == {"Instagram Reels", "Facebook Feed"}
    pagina = desenho.desenhar(d | {"inlead": quiz}, a, {}, False)
    assert "Leads do Inlead" in pagina and "{{ad.name}}" in pagina and "Analisar primeiro “betim”" in pagina and "<b>x</b>" not in pagina
    assert conferencia.conferir(d | {"inlead": quiz}, regras.analisar(d | {"inlead": quiz}))["problemas"] == []
    assert any("Inlead" in x["acao"] for x in regras.analisar(d | {"inlead": quiz})["ajustes"])


def test_ponto_de_atencao_e_o_criativo_que_perde_gente_na_triagem():
    """Dono, 28/12: muitos leads parados no SDR apontam o anúncio ruim, e o relatório mostra qual."""
    bom = [lead(i, "111", "Moto", "Acidente de moto", dia=i % 7, nivel=2, resp=5) for i in range(30)]
    ruim = [lead(100 + i, "222", "Mão", "Perda de dedo", dia=i % 7, nivel=1, resp=0) for i in range(30)]
    d = montar(bom + ruim)
    achou = calculo.pontos_de_atencao(d)
    assert [(c["leads"], c["parados"]) for c in achou] == [(30, 30)]
    a = regras.analisar(d)
    pagina = desenho.desenhar(d, a, {}, False)
    assert "Leads parados na triagem (SDR)" in pagina and "Ponto de atenção" in pagina and conferencia.conferir(d, a)["problemas"] == []
    assert calculo.pontos_de_atencao(montar(bom)) == []
    sozinho = montar(ruim)                                                          # um anúncio só na conta (Renata, 28/12)
    assert calculo.pontos_de_atencao(sozinho)[0]["parados"] == 30 and "Ponto de atenção" in desenho.desenhar(sozinho, regras.analisar(sozinho), {}, False)
