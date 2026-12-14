"""Família pedido_em_analise (produto Pedido em Análise, 12/12/2026): o lead já pediu QUALQUER benefício e o pedido está
parado no INSS. Nada do "previdenciário" (aposentado, sequela, vínculo) desqualifica aqui; só o advogado neste pedido."""
from app.cerebro import catalogo, turno


def _cfg(slug="pedido-em-analise-v2"):
    return {"catalogo": {"slug": slug}}


def test_tem_familia_propria():
    assert catalogo.familia_do_produto(_cfg()) == "pedido_em_analise"
    assert catalogo.familia_do_produto(_cfg("pedido-em-analise")) == "pedido_em_analise"
    assert not catalogo.e_bpc("pedido_em_analise")


def test_so_advogado_no_pedido_desqualifica():
    cfg = _cfg()
    assert set(catalogo.motivos_de_desqualificar(cfg)) == {"tem_advogado_no_caso"}
    assert catalogo.motivo_vale(cfg, "tem_advogado_no_caso", "sim", {})
    assert not catalogo.motivo_vale(cfg, "aposentado", "sim", {})
    assert not catalogo.motivo_vale(cfg, "sequela", "nao", {})
    assert not catalogo.motivo_vale(cfg, "recebe_beneficio", "aposentadoria", {})
    assert catalogo.FATOS_DA_FAMILIA["pedido_em_analise"] == ("tem_advogado_no_caso",)


def test_nenhum_beneficio_e_outro_beneficio():
    for fala in ("quero a aposentadoria", "queria saber do auxilio doenca", "quero o bpc", "preciso da pensao por morte"):
        assert not turno._pede_outro_beneficio([fala], "pedido_em_analise")


def test_regra_vocabulario_e_etiqueta():
    regra = catalogo.REGRAS_DA_FAMILIA["pedido_em_analise"]
    assert "dentro do prazo também segue" in regra and "não a aprovar" in regra
    assert "em análise" in catalogo.vocabulario_transcricao("pedido_em_analise")
    from app.automacoes import etiqueta_do_agente
    assert etiqueta_do_agente("Ana", _cfg()) == "⏳ Ana · Pedido em Análise"


def test_guia_do_assinante():
    assert "quem pediu o benefício" in catalogo.GUIA_DO_ASSINANTE["pedido_em_analise"]


def test_nao_deu_entrada_vai_para_a_equipe():
    regra = catalogo.REGRAS_DA_FAMILIA["pedido_em_analise"]
    assert "ainda não deu entrada" in regra
    assert "analise_humana" in regra


class _ProdutoAnalise:
    config = {"catalogo": {"slug": "pedido-em-analise-v2"}}


def _entrada(novas, historico=(), produto=None):
    return turno.Entrada(escritorio="Ferraz Advocacia", agente="Bia", etapa="sdr", novas=list(novas),
                         historico=list(historico), produto=produto)


def test_andamento_do_pedido_no_inss_nao_e_cliente_antigo():
    """Teste real de 13/12: no Pedido em Análise o lead fala do andamento do pedido NO INSS."""
    for fala in ("como está o andamento do meu pedido?", "tem novidade do meu pedido?", "alguma novidade do meu benefício"):
        assert not turno._cliente_antigo_pela_fala(_entrada([fala], produto=_ProdutoAnalise())), fala
        assert turno._cliente_antigo_pela_fala(_entrada([fala])), fala          # nos outros produtos continua valendo
    assert turno._cliente_antigo_pela_fala(_entrada(["já sou cliente de vocês"], produto=_ProdutoAnalise()))


def test_escolher_seguir_com_o_escritorio_nao_e_cliente_antigo():
    hist = [{"autor": "lead", "texto": "Só conversei com um advogado"},
            {"autor": "atendente", "texto": "Você quer continuar com ele ou prefere seguir com a gente?"}]
    assert not turno._cliente_antigo_pela_fala(_entrada(["Quero seguir com vocês"], hist, _ProdutoAnalise()))


def test_audio_de_honorarios_do_beneficio_certo():
    """Teste real de 13/12 (M286348): salário-maternidade recebeu o áudio de honorários do auxílio-doença."""
    inc, men = "https://m.invalid/hon-inc.ogg", "https://m.invalid/hon-men.ogg"
    permitidas = {catalogo.normalizar_url(inc), catalogo.normalizar_url(men)}
    roteiro = {"honorarios incapacidade": inc, "honorarios beneficio mensal": men}

    def motivo(fala_do_lead, url):
        e = turno.Entrada(escritorio="Ferraz", agente="Bia", etapa="closer", novas=["sim"], produto=_ProdutoAnalise(),
                          historico=[{"autor": "lead", "texto": fala_do_lead}], midias_roteiro=roteiro)
        return turno._honorario_de_outro_beneficio(e, {catalogo.normalizar_url(url)}, permitidas)

    assert "NÃO têm áudio" in motivo("Salário maternidade", inc)
    assert "NÃO têm áudio" in motivo("auxílio-reclusão do meu marido", men)
    assert "incapacidade" in motivo("Auxílio doença", men)
    assert "BPC" in motivo("pedi o BPC LOAS", inc)
    assert not motivo("Auxílio por incapacidade . acidente de trabalho", inc)     # auxílio-doença acidentário
    assert not motivo("aposentadoria por invalidez", inc)
    assert not motivo("pedi o BPC", men)
    assert not motivo("fiz a cirurgia e o INSS negou", men)                       # benefício não dito: nada


def test_audio_de_honorarios_errado_nao_volta_no_refazer():
    """Rodada 8 (13/12): a trava pediu o texto, mas o refazer devolveu o áudio da 1ª tentativa e saíram os dois."""
    assert "honorario_de_outro_beneficio" in turno._TRAVAS_DE_MIDIA


def test_explicacao_escrita_do_cenario_sai_quando_o_audio_vai_junto():
    """13/12 (teste real na conta LawChat): o Closer mandou "Funciona assim..." + o áudio do cenário A."""
    texto = {"tipo": "texto", "texto": "Funciona assim: primeiro a gente cobra o seu pedido por dentro do INSS."}
    audio = {"tipo": "midia", "url": "https://x/como-trabalhamos.ogg"}
    pergunta = {"tipo": "texto", "texto": "Essa solução faz sentido pra você?"}
    assert turno._sem_explicacao_escrita_do_cenario([texto, audio, pergunta]) == [audio, pergunta]
    assert turno._sem_explicacao_escrita_do_cenario([texto, pergunta]) == [texto, pergunta]   # sem áudio: o texto fica


def test_itens_com_check_saem_numa_mensagem_so():
    msgs = [{"tipo": "texto", "texto": "Imagino como é difícil."},
            {"tipo": "texto", "texto": "✅ Um advogado cobrando."},
            {"tipo": "texto", "texto": "✅ Sem ir ao INSS."},
            {"tipo": "texto", "texto": "✅ Tudo pelo celular.\n\n✅ Só paga se der certo."},
            {"tipo": "texto", "texto": "Posso te explicar como funciona o pagamento?"}]
    assert [m["texto"] for m in turno._itens_juntos(msgs)] == [
        "Imagino como é difícil.", "✅ Um advogado cobrando.\n✅ Sem ir ao INSS.\n✅ Tudo pelo celular.\n✅ Só paga se der certo.",
        "Posso te explicar como funciona o pagamento?"]


def test_resumo_novo_nao_e_pergunta_repetida():
    resumo = [{"tipo": "texto", "texto": "Deixa eu confirmar, Rayane: você pediu auxílio-reclusão há um mês. É isso?"}]
    class E:  # só o histórico importa
        historico = [{"autor": "lead", "texto": "Não"}]
    assert turno._resumo_novo(E, resumo)
    E.historico = [{"autor": "ia", "texto": "Deixa eu confirmar, Rayane: ... É isso?"}]
    assert not turno._resumo_novo(E, resumo)
